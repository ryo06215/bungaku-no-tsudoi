#!/usr/bin/env python3
"""本文とタイトルにルビ（ふりがな）を振ったHTMLを事前に生成するスクリプト。

実行時（Django側）では変換せず、生成済みファイルを読むだけにして、
ページ表示を速く保つための事前生成方式。

使い方:
    pip install pykakasi   # 生成時のみ必要（アプリの実行には不要）
    python3 scripts/make_ruby.py

生成物:
    data/texts_ruby/<元テキスト名>.html  … 本文（段落ごとに <p>、改行は <br>）
    data/ruby_titles.json               … {"slug": "タイトルのルビHTML"}

ルビは単語単位で振る。送り仮名など、読みと重なる前後の仮名は
ルビの対象から外す（例: 「待っ／まっ」→ 待に「ま」だけを振る）。
読みは辞書ベースのため、人名・固有名詞・古い用法では
本来の読みと違う場合がある。
"""
import csv
import html
import json
import re
import sys
from pathlib import Path

try:
    import pykakasi
except ImportError:
    sys.exit('pykakasi が必要です: pip install pykakasi')

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / 'data'
OUT_DIR = DATA / 'texts_ruby'

KANJI_RE = re.compile(r'[一-龯々〆ヶ]')

# 辞書が誤りやすい固有名詞などは手で確定させる
TITLE_OVERRIDES = {
    '蜘蛛': 'くも',
    '坊': 'ぼっ',
    '李徴': 'りちょう',
    '朱雀': 'すざく',
    '蟋蟀': 'こおろぎ',
    '丹塗': 'たんぬり',
}


def kata_to_hira(s):
    return ''.join(chr(ord(c) - 0x60) if 'ァ' <= c <= 'ヶ' else c for c in s)


def is_kana(c):
    return ('ぁ' <= c <= 'ん') or ('ァ' <= c <= 'ヶ') or c in 'ーゝゞヽヾ'


_kks = pykakasi.kakasi()


def ruby_segment(orig, hira):
    """1セグメント分をルビHTMLにする。漢字を含まなければそのまま返す。"""
    if not KANJI_RE.search(orig):
        return html.escape(orig)
    base, reading = orig, hira
    # 後ろの送り仮名を外す
    while base and reading and is_kana(base[-1]) and kata_to_hira(base[-1]) == reading[-1]:
        base, reading = base[:-1], reading[:-1]
    # 前の仮名を外す
    while base and reading and is_kana(base[0]) and kata_to_hira(base[0]) == reading[0]:
        base, reading = base[1:], reading[1:]
    if not base or not reading or not KANJI_RE.search(base):
        return html.escape(orig)
    # base は orig の部分文字列（前後を削った残り）なので位置を特定する
    start = orig.find(base)
    if start < 0:
        return html.escape(orig)
    pre, post = orig[:start], orig[start + len(base):]
    return (f'{html.escape(pre)}<ruby>{html.escape(base)}'
            f'<rt>{html.escape(reading)}</rt></ruby>{html.escape(post)}')


def to_ruby_html(text):
    out = []
    for item in _kks.convert(text):
        orig, hira = item['orig'], item['hira']
        if orig in TITLE_OVERRIDES:
            out.append(f'<ruby>{html.escape(orig)}<rt>{TITLE_OVERRIDES[orig]}</rt></ruby>')
        else:
            out.append(ruby_segment(orig, hira))
    return ''.join(out)


def main():
    OUT_DIR.mkdir(exist_ok=True)
    with open(DATA / 'works.csv', encoding='utf-8') as f:
        works = list(csv.DictReader(f))

    titles = {}
    for work in works:
        titles[work['slug']] = to_ruby_html(work['title'])
        src = DATA / 'texts' / work['file']
        text = src.read_text(encoding='utf-8').strip()
        paragraphs = re.split(r'\n\s*\n', text)
        html_paras = []
        for para in paragraphs:
            lines = [to_ruby_html(line) for line in para.split('\n')]
            html_paras.append('<p>' + '<br>\n'.join(lines) + '</p>')
        dest = OUT_DIR / (Path(work['file']).stem + '.html')
        dest.write_text('\n'.join(html_paras), encoding='utf-8')
        kanji_ruby = sum(p.count('<ruby>') for p in html_paras)
        print(f"{work['slug']}: ルビ {kanji_ruby} 件 -> {dest.name}")

    (DATA / 'ruby_titles.json').write_text(
        json.dumps(titles, ensure_ascii=False, indent=1), encoding='utf-8')
    print('titles:', titles)


if __name__ == '__main__':
    main()
