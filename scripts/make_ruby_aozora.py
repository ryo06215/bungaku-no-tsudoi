#!/usr/bin/env python3
"""ルビを青空文庫公式の「ルビありテキスト」の注記を正として生成する。

方針（2026-12-10 りょうの指定）:
- 読みは作品本来の読みに従う。青空文庫の注記（底本に基づく校正済みの読み）を
  最優先する。例: 『こころ』の「私」は わたし ではなく わたくし。
- ただしルビON時は今まで通り「全部の漢字」にルビを出す（変えない）。
  青空文庫は注記箇所が限られるので、不足分は次の順で補う:
  1. その作品の注記から作った「作品内読み辞書」（同じ語は作品中ずっと同じ読み。
     注記が無い出現箇所にも作品の読みを適用する。読みが割れる語は辞書に入れない）
  2. 辞書（pykakasi）による推定（従来方式。make_ruby.py の変換を再利用）

外字（※）の扱い:
  青空文庫テキストではJIS外の漢字が「※」で表され、従来の本文ではその字が
  抜け落ちていた（例: 「挘《も》ぎ取る」が「ぎ取る」になっていた）。
  XHTML版の外字コード（JIS X 0213 面区点）から本来の漢字を復元し、
  data/texts/*.txt とルビHTMLの両方に反映する。行の並びは変えないので
  付箋・しおりの行番号（line_index）はずれない。

使い方:
    python3 scripts/make_ruby_aozora.py   # pykakasi が必要（生成時のみ）

- 対象9作品の「ルビありテキスト」と「XHTML版」を青空文庫から取得して変換し、
  data/texts_ruby/*.html と（外字がある作品は）data/texts/*.txt を更新する。
- 生成後、ルビを外した本文が新しい data/texts/*.txt と行単位で完全一致する
  か検証し、一致した作品だけ書き出す。
- 『雨ニモマケズ』は青空文庫にルビ注記が存在しない（カタカナ主体の詩で
  漢字も標準的な読みのみ）ため対象外。従来の生成結果をそのまま使う。
- タイトルルビ（data/ruby_titles.json）は手直し済みのものを維持し触らない。
"""
import html
import re
import sys
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_ruby import to_ruby_html as kakasi_ruby_html  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / 'data'
OUT_DIR = DATA / 'texts_ruby'
CACHE = Path('/tmp/aozora_ruby_src')

# slug -> (ルビありテキストzip, XHTML) の URL（いずれも新字新仮名版）
SOURCES = {
    'kokoro': ('https://www.aozora.gr.jp/cards/000148/files/773_ruby_5968.zip',
               'https://www.aozora.gr.jp/cards/000148/files/773_14560.html'),
    'wagahai': ('https://www.aozora.gr.jp/cards/000148/files/789_ruby_5639.zip',
                'https://www.aozora.gr.jp/cards/000148/files/789_14547.html'),
    'botchan': ('https://www.aozora.gr.jp/cards/000148/files/752_ruby_2438.zip',
                'https://www.aozora.gr.jp/cards/000148/files/752_14964.html'),
    'ningen-shikkaku': ('https://www.aozora.gr.jp/cards/000035/files/301_ruby_5915.zip',
                        'https://www.aozora.gr.jp/cards/000035/files/301_14912.html'),
    'hashire-melos': ('https://www.aozora.gr.jp/cards/000035/files/1567_ruby_4948.zip',
                      'https://www.aozora.gr.jp/cards/000035/files/1567_14913.html'),
    'rashomon': ('https://www.aozora.gr.jp/cards/000879/files/127_ruby_150.zip',
                 'https://www.aozora.gr.jp/cards/000879/files/127_15260.html'),
    'kumo-no-ito': ('https://www.aozora.gr.jp/cards/000879/files/92_ruby_164.zip',
                    'https://www.aozora.gr.jp/cards/000879/files/92_14545.html'),
    'sangetsuki': ('https://www.aozora.gr.jp/cards/000119/files/624_ruby_5668.zip',
                   'https://www.aozora.gr.jp/cards/000119/files/624_14544.html'),
    'ginga-tetsudo-no-yoru': ('https://www.aozora.gr.jp/cards/000081/files/456_ruby_145.zip',
                              'https://www.aozora.gr.jp/cards/000081/files/456_15050.html'),
}

DIRECTIVE_RE = re.compile(r'［＃[^］]*］')
RUBY_RE = re.compile(r'｜([^《》]+)《([^》]+)》|([一-龯々〆ヶ※]+)《([^》]+)》|(※)《([^》]+)》')
KANJI_RE = re.compile(r'[一-龯々〆ヶ]')


def fetch_bytes(url):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / url.rsplit('/', 1)[-1]
    if not path.exists():
        urllib.request.urlretrieve(url, path)
    return path.read_bytes()


def fetch_ruby_text(url):
    zpath = CACHE / url.rsplit('/', 1)[-1]
    if not zpath.exists():
        fetch_bytes(url)
    with zipfile.ZipFile(zpath) as z:
        txt_name = [n for n in z.namelist() if n.endswith('.txt')][0]
        raw = z.read(txt_name)
    return raw.decode('shift_jis', errors='replace')


def jisx0213_to_unicode(plane, ku, ten):
    if plane == 1:
        return bytes([ku + 0xA0, ten + 0xA0]).decode('euc_jisx0213')
    return bytes([0x8F, ku + 0xA0, ten + 0xA0]).decode('euc_jisx0213')


def fetch_xhtml_stream(xhtml_url):
    """XHTML版 main_text をプレーン文字列化する。外字画像は \x00 に置換し、
    その JIS X 0213 コード (plane, ku, ten) を出現順に集める。
    戻り値: (文字列, [コード...])"""
    text = fetch_bytes(xhtml_url).decode('shift_jis', errors='replace')
    m = re.search(r'<div class="main_text">(.*?)<div class="bibliographical_information">',
                  text, re.S)
    main = m.group(1) if m else text
    # XHTMLでは外字が ※［＃…］ の注記（span.notes の場合もある）で書かれる
    # ことがある。実文字に直しておく
    def code_directive(m):
        return decode_code((int(m.group(1)), int(m.group(2)), int(m.group(3))))
    main = re.sub(r'※(?:<span class="notes">)?［＃[^］]*?第[34]水準(\d)-(\d+)-(\d+)[^］]*］(?:</span>)?',
                  code_directive, main)
    main = re.sub(r'※(?:<span class="notes">)?［＃小書き(?:平仮名|片仮名)(.)[^］]*］(?:</span>)?',
                  r'\1', main)
    # 編集注（底本では…など）は本文ではないので丸ごと落とす
    main = re.sub(r'<span class="notes">.*?</span>', '', main, flags=re.S)
    main = DIRECTIVE_RE.sub('', main)
    codes = []

    def img_repl(m):
        tag = m.group(0)
        cm = re.search(r'第[34]水準(\d)-(\d+)-(\d+)', tag)
        if not cm:
            cm = re.search(r'gaiji/(\d+)-(\d+)/\1-\2-(\d+)\.png', tag)
        codes.append(tuple(int(g) for g in cm.groups()) if cm else None)
        return '\x00'

    main = re.sub(r'<img[^>]*class="gaiji"[^>]*>', img_repl, main)
    main = re.sub(r'<rt>.*?</rt>', '', main, flags=re.S)
    main = re.sub(r'<rp>.*?</rp>', '', main, flags=re.S)
    main = re.sub(r'<[^>]+>', '', main)
    main = html.unescape(main)
    main = re.sub(r'[\r\n\t ]', '', main)
    return main, codes


def decode_code(code):
    if code is None:
        return '※'
    try:
        return jisx0213_to_unicode(*code)
    except Exception:
        return '※'


def gaiji_restoration(xhtml_url, p_body):
    """本文（※入り）に対応する外字の復元文字リストを出現順に返す。失敗時は None。

    XHTMLの文字列と本文を位置合わせして復元する（XHTMLが実文字で
    書いている外字にも対応）。位置合わせができなければ、
    外字画像の出現順にコードから復元する（数が一致する場合のみ）。
    """
    stream, codes = fetch_xhtml_stream(xhtml_url)
    flat = stream.replace('\x00', '※')
    # 半角スペースの有無が版によって違う（例:「Z. Marcus」vs「Z.Marcus」）ため、
    # 本文側のスペースを取り除いて位置合わせする
    np_body = p_body.replace(' ', '')
    # 先頭から最初の※までの文字列で開始位置を決める
    first_gaiji = np_body.find('※')
    head = np_body if first_gaiji < 0 else np_body[:first_gaiji]
    start = flat.find(head[:2000])
    if start < 0:
        if len(codes) == p_body.count('※'):
            return [decode_code(c) for c in codes]
        return None
    # 2ポインタで歩行する。※の位置ではXHTML側の1字（実文字 or 外字画像）を
    # 復元字として記録する。それ以外の不一致は、どちらか一方の数文字スキップ
    # で再同期できれば許容する（〔〕の有無など版による表記の違い）
    chars = []
    ci = stream[:start].count('\x00')
    i, j = 0, start
    skips = 0
    while i < len(np_body):
        pc = np_body[i]
        if pc == '※':
            if j >= len(stream):
                return None
            xc = stream[j]
            if xc == '\x00':
                chars.append(decode_code(codes[ci]) if ci < len(codes) else '※')
                ci += 1
            else:
                chars.append(xc)
            i += 1
            j += 1
            continue
        if j < len(flat) and flat[j] == pc:
            if stream[j] == '\x00':
                ci += 1
            i += 1
            j += 1
            continue
        # 再同期: P側かX側の1〜3文字を読み飛ばす
        resync = False
        for skip_p in range(0, 4):
            for skip_x in range(0, 4):
                if skip_p == 0 and skip_x == 0:
                    continue
                ni, nj = i + skip_p, j + skip_x
                if ni < len(np_body) and nj < len(flat) and \
                        np_body[ni] == flat[nj] and np_body[ni] != '※':
                    if '\x00' in stream[j:nj]:
                        ci += stream[j:nj].count('\x00')
                    i, j = ni, nj
                    skips += skip_p + skip_x
                    resync = True
                    break
            if resync:
                break
        if not resync or skips > 200:
            return None
    if len(chars) != p_body.count('※'):
        return None
    return chars


def tokenize(annotated_text):
    """全文を (文字, span_id) の列に分解する。spans[span_id] = 読み。"""
    entries, spans = [], []
    for line in annotated_text.replace('\r\n', '\n').split('\n'):
        line = DIRECTIVE_RE.sub('', line)
        pos = 0
        for m in RUBY_RE.finditer(line):
            for ch in line[pos:m.start()]:
                entries.append((ch, None))
            base = m.group(1) or m.group(3) or m.group(5)
            reading = m.group(2) or m.group(4) or m.group(6)
            sid = len(spans)
            spans.append(reading)
            for ch in base:
                entries.append((ch, sid))
            pos = m.end()
        for ch in line[pos:]:
            entries.append((ch, None))
    return entries, spans


def select_body(entries, current_text):
    """現在の本文（非空行を連結した文字列）に一致する範囲の entries を切り出す。"""
    cur_joined = ''.join(ln for ln in current_text.split('\n') if ln.strip())
    proj, idx_map = [], []
    for i, (ch, sid) in enumerate(entries):
        if ch == '※':
            continue
        idx_map.append(i)
        proj.append(ch)
    proj = ''.join(proj)
    start = proj.find(cur_joined)
    if start < 0:
        return None, '本文が原文ストリームに見つからない'
    end = start + len(cur_joined)
    first_entry = idx_map[start]
    last_entry = idx_map[end - 1]
    selected = entries[first_entry:last_entry + 1]
    # 検証: ※を除いた投影が現在の本文と完全一致すること
    check = ''.join(ch for ch, _ in selected if ch != '※')
    if check != cur_joined:
        return None, '切り出し検証NG'
    return selected, 'OK'


def restore_and_regroup(selected, spans, gaiji_chars, current_text):
    """外字を復元し、現在の行構造に合わせて (行 -> アイテム列) を作る。

    アイテム: ('t', テキスト) または ('r', 底文, 読み)
    戻り値: (行アイテム列リスト, 新しいプレーン行リスト, 復元した外字リスト)
    """
    gaiji_iter = iter(gaiji_chars)
    restored = []
    # 選択範囲を (文字, span_id, 外字か) の列にする（※は本来の漢字に置換）
    items = []
    for ch, sid in selected:
        if ch == '※':
            rc = next(gaiji_iter, '※')
            restored.append(rc)
            items.append((rc, sid, True))
        else:
            items.append((ch, sid, False))
    cur_lines = [ln for ln in current_text.split('\n') if ln.strip()]
    lines_items, new_lines = [], []
    pos = 0
    for cur_line in cur_lines:
        need = len(cur_line)  # この行で消費すべき「外字でない文字」の数
        line_items, buf, cur_span, span_buf = [], [], None, []
        new_chars = []
        while pos < len(items) and (need > 0 or items[pos][2]):
            ch, sid, is_gaiji = items[pos]
            pos += 1
            if not is_gaiji:
                need -= 1
            new_chars.append(ch)
            if sid is None:
                if cur_span is not None:
                    line_items.append(('r', ''.join(span_buf), spans[cur_span]))
                    cur_span, span_buf = None, []
                buf.append(ch)
            else:
                if buf:
                    line_items.append(('t', ''.join(buf)))
                    buf = []
                if cur_span is not None and cur_span != sid:
                    line_items.append(('r', ''.join(span_buf), spans[cur_span]))
                    span_buf = []
                cur_span = sid
                span_buf.append(ch)
        if buf:
            line_items.append(('t', ''.join(buf)))
        if cur_span is not None:
            line_items.append(('r', ''.join(span_buf), spans[cur_span]))
        lines_items.append(line_items)
        new_lines.append(''.join(new_chars))
    return lines_items, new_lines, restored


def build_work_dict(lines_items):
    readings = defaultdict(Counter)
    for items in lines_items:
        for item in items:
            if item[0] == 'r' and KANJI_RE.search(item[1]):
                readings[item[1]][item[2]] += 1
    work_dict, conflicts = {}, 0
    for base, counter in readings.items():
        top, top_n = counter.most_common(1)[0]
        total = sum(counter.values())
        # 読みが1つに定まる語はその読みを採用。割れる語でも8割以上を
        # 占める読みがあればそれを作品の読みとする（例: 『こころ』の
        # 私 = わたくし 71件 / わたし 4件 → わたくし。注記のある箇所は
        # 注記通りが優先されるので、少数派の読みも正しい場所では残る）
        if len(counter) == 1 or top_n / total >= 0.8:
            work_dict[base] = top
        else:
            conflicts += 1
    return work_dict, conflicts


def _strip_ruby(s):
    s = re.sub(r'<rt>[^<]*</rt>', '', s)
    s = s.replace('<ruby>', '').replace('</ruby>', '')
    return html.unescape(s)


def safe_kakasi_html(fragment):
    """pykakasi変換で文字が落ちていないか検証し、落ちていたら1字ずつ変換する。"""
    out = kakasi_ruby_html(fragment)
    if _strip_ruby(out) == fragment:
        return out
    parts = []
    for ch in fragment:
        o = kakasi_ruby_html(ch)
        parts.append(o if _strip_ruby(o) == ch else html.escape(ch))
    return ''.join(parts)


def fill_fragment(fragment, work_dict, by_first, gaiji_set=frozenset()):
    if not fragment:
        return ''
    # 復元した外字は pykakasi が知らない字で、後ろの字を巻き込んで
    # 消してしまうことがある。外字の位置で断片を割り、外字はそのまま出す
    if gaiji_set and any(c in gaiji_set for c in fragment):
        out, buf = [], []
        for ch in fragment:
            if ch in gaiji_set:
                if buf:
                    out.append(fill_fragment(''.join(buf), work_dict, by_first))
                    buf = []
                out.append(html.escape(ch))
            else:
                buf.append(ch)
        if buf:
            out.append(fill_fragment(''.join(buf), work_dict, by_first))
        return ''.join(out)
    out, buf, i = [], [], 0
    while i < len(fragment):
        matched = None
        for base in by_first.get(fragment[i], ()):
            if fragment.startswith(base, i):
                matched = base
                break
        if matched:
            if buf:
                out.append(safe_kakasi_html("".join(buf)))
                buf = []
            out.append(f'<ruby>{html.escape(matched)}<rt>'
                       f'{html.escape(work_dict[matched])}</rt></ruby>')
            i += len(matched)
        else:
            buf.append(fragment[i])
            i += 1
    if buf:
        out.append(safe_kakasi_html("".join(buf)))
    return ''.join(out)


def convert_line(items, work_dict, by_first, gaiji_set):
    out = []
    for item in items:
        if item[0] == 'r':
            out.append(f'<ruby>{html.escape(item[1])}<rt>{html.escape(item[2])}</rt></ruby>')
        else:
            out.append(fill_fragment(item[1], work_dict, by_first, gaiji_set))
    return ''.join(out)


def build_html(lines_items, current_text, work_dict, gaiji_set):
    by_first = defaultdict(list)
    for base in sorted(work_dict, key=len, reverse=True):
        by_first[base[0]].append(base)
    line_iter = iter(lines_items)
    out_paras = []
    for para in re.split(r'\n\s*\n', current_text.strip()):
        lines = [convert_line(next(line_iter), work_dict, by_first, gaiji_set)
                 for _ in para.split('\n') if _.strip()]
        out_paras.append('<p>' + '<br>\n'.join(lines) + '</p>')
    return '\n'.join(out_paras)


def strip_ruby_html(html_text):
    s = re.sub(r'<rt>[^<]*</rt>', '', html_text)
    s = s.replace('<ruby>', '').replace('</ruby>', '')
    s = s.replace('<br>', '\n').replace('<p>', '').replace('</p>', '\n')
    return html.unescape(s)


def replace_lines(current_text, new_lines):
    it = iter(new_lines)
    out = []
    for ln in current_text.split('\n'):
        out.append(next(it) if ln.strip() else ln)
    return '\n'.join(out)


def main():
    import csv
    with open(DATA / 'works.csv', encoding='utf-8') as f:
        works = {w['slug']: w for w in csv.DictReader(f)}

    for slug, (ruby_url, xhtml_url) in SOURCES.items():
        work = works[slug]
        text_path = DATA / 'texts' / work['file']
        current = text_path.read_text(encoding='utf-8')
        entries, spans = tokenize(fetch_ruby_text(ruby_url))
        selected, info = select_body(entries, current)
        if selected is None:
            print(f'!! {slug}: 変換しませんでした（{info}）')
            continue
        n_gaiji = sum(1 for ch, _ in selected if ch == '※')
        p_body = ''.join(ch for ch, _ in selected)
        gaiji_chars = gaiji_restoration(xhtml_url, p_body) if n_gaiji else []
        if gaiji_chars is None or len(gaiji_chars) != n_gaiji:
            print(f'!! {slug}: 外字の復元に失敗しました（本文の外字 {n_gaiji} 字）'
                  '。変換を中止します')
            continue
        lines_items, new_lines, restored = restore_and_regroup(
            selected, spans, gaiji_chars, current)
        if len(new_lines) != len([ln for ln in current.split('\n') if ln.strip()]):
            print(f'!! {slug}: 行数の検証NG')
            continue
        work_dict, conflicts = build_work_dict(lines_items)
        html_out = build_html(lines_items, current, work_dict, set(gaiji_chars))
        got = [ln for ln in strip_ruby_html(html_out).split('\n') if ln.strip()]
        if got != new_lines:
            print(f'!! {slug}: ルビ除去後の本文が新しい本文と一致しません')
            continue
        if restored:
            text_path.write_text(replace_lines(current, new_lines), encoding='utf-8')
        dest = OUT_DIR / (Path(work['file']).stem + '.html')
        dest.write_text(html_out, encoding='utf-8')
        uniq = sorted(set(restored))
        print(f"{slug}: ルビ {html_out.count('<ruby>')} 件 / 作品内辞書 {len(work_dict)} 語"
              f"（読みが割れて辞書外: {conflicts} 語） / 外字復元 {len(restored)} 字"
              f"{'（' + '・'.join(uniq) + '）' if uniq else ''} -> {dest.name}")


if __name__ == '__main__':
    main()
