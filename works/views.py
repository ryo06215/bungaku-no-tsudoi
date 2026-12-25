import csv
import json
import secrets
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.http import Http404, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from django.db.models import Count, Exists, F, OuterRef

from .forms import ImpressionForm, NarikiriRoomForm, ReadingForm
from .models import (
    NARIKIRI_ROOM_TTL, ROOM_PRESENCE_TTL, Bookmark, Fusen, Impression,
    NarikiriRoom, Reading, ReadingLike, RoomPresence,
)

WORKS_CSV = settings.DATA_DIR / 'works.csv'
TEXTS_DIR = settings.DATA_DIR / 'texts'

# 通話ルーム（Jitsi Meet）。ルーム名は「接頭辞＋作品slug」で作品ごとに決定的に作る。
# 接続先は Freifunk München が運営する公開Jitsi（meet.ffmuc.net）。
# meet.jit.si は最初の入室者にモデレーターとしてのログインが求められるため、
# アカウント不要で会議を始められるこちらを使っている。
JITSI_BASE_URL = 'https://meet.ffmuc.net/'
JITSI_ROOM_PREFIX = 'bungaku-tsudoi-'
# 入室時はビデオOFF・マイクONで始める（顔出しなしで声だけで参加できるように）。
# あわせて表示言語を日本語にする（config.defaultLanguage）。
# Jitsiのフラグメント指定では文字列の値はJSON文字列として渡す必要があるため、
# ダブルクォートごとURLエンコードして付ける。
JITSI_CONFIG_FRAGMENT = (
    '#config.startWithVideoMuted=true'
    '&config.startWithAudioMuted=false'
    '&config.defaultLanguage=%22ja%22'
)


def jitsi_room_url(slug, title=None):
    """作品slugから通話ルームのURLを作る。

    ルーム名（URL部分）は推測されにくさとURLの都合でローマ字のままにし、
    会議の表示タイトル（config.subject）で「『作品名』の通話ルーム」という
    日本語タイトルを出す。日本語はURLエンコードしてフラグメントに入れる。
    """
    url = f'{JITSI_BASE_URL}{JITSI_ROOM_PREFIX}{slug}{JITSI_CONFIG_FRAGMENT}'
    if title:
        subject = quote(f'"『{title}』の通話ルーム"', safe='')
        url += f'&config.subject={subject}'
    return url


def narikiri_jitsi_url(room, work_title):
    """なりきり部屋専用の通話URL。ルーム名は部屋ごとに一意で、
    推測しにくい room_key を含める。表示タイトルは役名入りにする。"""
    url = (
        f'{JITSI_BASE_URL}{JITSI_ROOM_PREFIX}narikiri-{room.pk}-{room.room_key}'
        f'{JITSI_CONFIG_FRAGMENT}'
    )
    subject = quote(
        f'"『{work_title}』なりきり部屋（{room.host_role}×{room.wanted_role}）"',
        safe='',
    )
    return url + f'&config.subject={subject}'


# なりきり部屋の作成時にチップで選べる主要登場人物（自由入力も可）。
NARIKIRI_CHARACTERS = {
    'kokoro': ['私', '先生', 'K', 'お嬢さん', '奥さん'],
    'wagahai': ['猫', '苦沙弥', '迷亭', '寒月', '東風'],
    'botchan': ['坊っちゃん', '赤シャツ', '山嵐', 'うらなり', '清'],
    'ningen-shikkaku': ['葉蔵', '竹一', '堀木', 'ヨシ子', 'ツネ子'],
    'hashire-melos': ['メロス', 'セリヌンティウス', '王', '妹', '花婿'],
    'rashomon': ['下人', '老婆'],
    'kumo-no-ito': ['犍陀多', 'お釈迦様'],
    'sangetsuki': ['李徴', '袁傒'],
    'ginga-tetsudo-no-yoru': ['ジョバンニ', 'カムパネルラ', 'ザネリ', '鳥捕り'],
    'ame-nimo-makezu': ['私（語り手）', '農家の人'],
}


RUBY_TITLES_JSON = settings.DATA_DIR / 'ruby_titles.json'
RUBY_TEXTS_DIR = settings.DATA_DIR / 'texts_ruby'


@lru_cache(maxsize=1)
def load_ruby_titles():
    """タイトルのルビHTML（scripts/make_ruby.py で事前生成）。なければ空。"""
    try:
        return json.loads(RUBY_TITLES_JSON.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=None)
def load_ruby_body_cached(file_name):
    """本文のルビHTML（事前生成済み）。なければ None（通常表示にフォールバック）。"""
    path = RUBY_TEXTS_DIR / (Path(file_name).stem + '.html')
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return None


def load_ruby_body(work):
    return load_ruby_body_cached(work['file'])


@lru_cache(maxsize=None)
def load_text_body_cached(file_name):
    """本文テキスト（data/texts/）。なければ None。
    吾輩は約958KBあり、作品ページを開くたびに読み直すとサーバーが重いので
    ルビHTMLと同じくキャッシュする（反映時の Reload で自然に更新される）。"""
    path = TEXTS_DIR / file_name
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return None


@lru_cache(maxsize=None)
def load_paragraphs_cached(file_name):
    """段落リスト（付箋・しおりの line_index の対応表）もキャッシュする。
    呼び出し側は len() と添字参照だけなので tuple のまま返してよい。"""
    body = load_text_body_cached(file_name) or ''
    return tuple(line.strip() for line in body.split('\n') if line.strip())


def split_ruby_parts(html, limit=120000):
    """長い作品のルビHTMLを、スマホでも軽く開ける大きさに分ける。
    </p> と <br>（段落の切れ目）で切り、切れた <p> は閉じ直す。
    各部分の段落番号（unit）の開始位置も返す。段落数は元のHTMLの
    <p> の数＋<br> の数と一致させる（JS側の unit 分割と対応）。"""
    if not html or len(html) <= limit:
        return [(html, 0)]
    parts = []
    buf = ''
    offset = 0          # 今の部分の開始段落番号
    units_in_buf = 0    # 今の部分に含まれる元の段落数
    in_p = False
    for token in re.split(r'(<p>|</p>|<br>)', html):
        if not token:
            continue
        if token == '<p>':
            in_p = True
            units_in_buf += 1
        elif token == '</p>':
            in_p = False
        elif token == '<br>':
            units_in_buf += 1
        buf += token
        if len(buf) >= limit and token in ('</p>', '<br>'):
            if token == '<br>':
                # 次の段落は次の部分の先頭になるので、<br> 自体は残さない
                buf = buf[:-len('<br>')]
                units_in_buf -= 1
            if in_p:
                buf += '</p>'
            parts.append((buf, offset))
            offset += units_in_buf
            # <p> の途中から始まる部分は、先頭の段落が1つある
            units_in_buf = 1 if in_p else 0
            buf = '<p>' if in_p else ''
    if buf and buf != '<p>':
        parts.append((buf, offset))
    return parts

@lru_cache(maxsize=None)
def split_ruby_parts_cached(file_name):
    return split_ruby_parts(load_ruby_body_cached(file_name))


def load_works():
    """data/works.csv から作品一覧を読み込む（授業の書籍アプリと同じ流れ）。"""
    with open(WORKS_CSV, encoding='utf-8') as f:
        works = list(csv.DictReader(f))
    ruby_titles = load_ruby_titles()
    for work in works:
        work['title_ruby'] = ruby_titles.get(work['slug'], work['title'])
    return works


def get_work_or_404(slug):
    work = next((w for w in load_works() if w['slug'] == slug), None)
    if work is None:
        raise Http404('作品が見つかりません')
    return work


# 「夜の書架」の背表紙の並びと色（作品ごとに固定）。色はモックA案の配色。
BOOKSHELF = [
    ('kokoro', '#263460'), ('rashomon', '#5c2c34'),
    ('ginga-tetsudo-no-yoru', '#1e464e'), ('hashire-melos', '#463668'),
    ('ningen-shikkaku', '#34343a'), ('wagahai', '#604824'),
    ('botchan', '#2c4e36'), ('kumo-no-ito', '#3a2c54'),
    ('sangetsuki', '#543a28'), ('ame-nimo-makezu', '#243e5c'),
]


def index(request):
    """作品一覧ページ（夜の書架）。"""
    works = load_works()
    by_slug = {w['slug']: w for w in works}
    impression_counts = {
        row['work_slug']: row['n']
        for row in Impression.objects.values('work_slug').annotate(n=Count('id'))
    }
    cutoff = timezone.now() - ROOM_PRESENCE_TTL
    participant_counts = {
        row['work_slug']: row['n']
        for row in RoomPresence.objects.filter(joined_at__gte=cutoff)
        .values('work_slug').annotate(n=Count('id'))
    }
    shelf = []
    for i, (slug, color) in enumerate(BOOKSHELF):
        work = by_slug.get(slug)
        if work is None:
            continue
        work['spine_color'] = color
        # 背表紙の高さを少しずつ変えて、本棚らしくする
        work['spine_height'] = 100 - (i * 37) % 13
        work['impression_count'] = impression_counts.get(slug, 0)
        work['participant_count'] = participant_counts.get(slug, 0)
        shelf.append(work)
    # 書架に載っていない作品があっても落とさない
    shelf += [w for w in works if w not in shelf]
    return render(request, 'works/index.html', {'works': shelf})


def detail(request, slug):
    """作品本文を読むページ。本文は data/texts/ のテキストファイルから読む。
    通話ルーム（Jitsi Meet）への入室案内と、その作品への感想一覧・
    ログイン中の人向けの投稿フォームを出す。"""
    work = get_work_or_404(slug)

    if request.method == 'POST':
        if not request.user.is_authenticated:
            return redirect('login')
        form = ImpressionForm(request.POST)
        if form.is_valid():
            # 手書き画像のファイル名に使うため、保存前に作品と投稿者を入れる。
            form.instance.work_slug = slug
            form.instance.author = request.user
            form.save()
            return redirect('detail', slug=slug)
    else:
        form = ImpressionForm()

    body = load_text_body_cached(work['file'])

    impressions = Impression.objects.filter(work_slug=slug)

    # 付箋（ログイン中のユーザー本人のものだけ）。一覧には段落の冒頭も出す。
    fusens = []
    bookmark = None
    if request.user.is_authenticated and body:
        paragraphs = load_paragraphs_cached(work['file'])
        fusens = list(Fusen.objects.filter(user=request.user, work_slug=slug))
        for fusen in fusens:
            if 0 <= fusen.line_index < len(paragraphs):
                fusen.excerpt = paragraphs[fusen.line_index][:60]
                # 感想の「良かった一文」にそのまま入れられる形（200字以内）。
                fusen.quote = quote_from_paragraph(paragraphs[fusen.line_index])
            else:
                fusen.excerpt = ''
                fusen.quote = ''
        # しおり（自分のものが1つだけ）。冒頭も添えて「続きから読む」の目印にする。
        bookmark = Bookmark.objects.filter(user=request.user, work_slug=slug).first()
        if bookmark is not None:
            if 0 <= bookmark.line_index < len(paragraphs):
                bookmark.excerpt = paragraphs[bookmark.line_index][:60]
            else:
                bookmark.excerpt = ''

    # 長い作品は部分ごとに分けて表示する（スマホで真っ黒・空白になる対策）。
    parts = split_ruby_parts_cached(work['file'])
    try:
        part_no = int(request.GET.get('part', '1'))
    except ValueError:
        part_no = 1
    part_no = min(max(part_no, 1), len(parts))
    body_ruby, unit_offset = parts[part_no - 1]
    # 各部分が受け持つ段落番号の範囲（しおり・付箋ジャンプ用）
    part_ranges = []
    for i, (part_html, start) in enumerate(parts):
        if i + 1 < len(parts):
            end = parts[i + 1][1]
        else:
            end = start + (part_html.count('<p>') + part_html.count('<br>') if part_html else 0)
        part_ranges.append([start, end])

    # みんなの朗読（人気順＝いいね数→再生回数→新しい順）。
    readings = attach_work_titles(list(annotated_readings(
        Reading.objects.filter(work_slug=slug), request.user
    ).order_by('-like_count', '-play_count', '-created_at')[:50]))
    # 録音するときの目安に、本文の冒頭を出す。
    reading_opening = ''
    if body:
        reading_opening = '\n'.join(load_paragraphs_cached(work['file'])[:3])[:400]

    return render(request, 'works/detail.html', {
        'work': work,
        'readings': readings,
        'reading_opening': reading_opening,
        'roudoku_text_slug': slug,
        'roudoku_form_action': reverse('post_reading', kwargs={'slug': slug}),
        'body': body,
        'body_ruby': body_ruby,
        'part_no': part_no,
        'part_count': len(parts),
        'unit_offset': unit_offset,
        'part_ranges_json': json.dumps(part_ranges),
        'impressions': impressions,
        'form': form,
        'fusens': fusens,
        'bookmark': bookmark,
        'jitsi_room_url': jitsi_room_url(slug, work['title']),
    })


def quote_from_paragraph(paragraph, limit=200):
    """付箋を付けた段落から、感想の「良かった一文」（200字まで）に入る
    形を取り出す。段落が短ければそのまま。長い場合は文の区切り
    （。！？など）で切って、入る範囲でできるだけ多く残す。
    最初の一文だけで200字を超える場合は、読点など自然な位置で切って
    「…」を付ける。"""
    text = paragraph.strip()
    if len(text) <= limit:
        return text
    # 文末記号と、それに続く閉じ括弧・引用符までを一文として分ける。
    sentences = re.findall(r'[^。！？…]+[。！？…]+[」』）】]*|[^。！？…]+$', text)
    quote = ''
    for sentence in sentences:
        if len(quote) + len(sentence) > limit:
            break
        quote += sentence
    if quote:
        return quote
    # 最初の一文が長すぎる場合：200字以内で最後の読点・区切りで切る。
    head = text[:limit - 1]
    cut = max(head.rfind(mark) for mark in '、，・：；')
    if cut >= limit // 2:
        head = head[:cut + 1]
    return head + '…'


def split_paragraphs(body):
    """本文テキストを「空行を除いた行」のリストにする。
    付箋の line_index はこの番号で、ルビHTML側の段落（<br>区切り）と
    全作品で1対1に対応する。"""
    return [line.strip() for line in body.split('\n') if line.strip()]


@login_required
@require_POST
def add_fusen(request, slug):
    """本文の段落に付箋を付ける。段落番号（line_index）とメモ（空でも可）を
    受け取り、自分の付箋として保存する。"""
    work = get_work_or_404(slug)
    paragraphs = load_paragraphs_cached(work['file'])
    try:
        line_index = int(request.POST.get('line_index', ''))
    except ValueError:
        raise Http404('段落が見つかりません')
    if not 0 <= line_index < len(paragraphs):
        raise Http404('段落が見つかりません')
    memo = request.POST.get('memo', '').strip()[:300]
    Fusen.objects.create(
        user=request.user, work_slug=slug,
        line_index=line_index, memo=memo,
    )
    url = reverse('detail', kwargs={'slug': slug})
    return HttpResponseRedirect(url + '#fusen')


@login_required
@require_POST
def set_bookmark(request, slug):
    """「ここまで読んだ」のしおりを挟む。作品ごとに1つだけで、
    挟み直すと新しい位置に移る。"""
    work = get_work_or_404(slug)
    paragraphs = load_paragraphs_cached(work['file'])
    try:
        line_index = int(request.POST.get('line_index', ''))
    except ValueError:
        raise Http404('段落が見つかりません')
    if not 0 <= line_index < len(paragraphs):
        raise Http404('段落が見つかりません')
    Bookmark.objects.update_or_create(
        user=request.user, work_slug=slug,
        defaults={'line_index': line_index},
    )
    url = reverse('detail', kwargs={'slug': slug})
    return HttpResponseRedirect(url + '#bookmark')


@login_required
@require_POST
def delete_bookmark(request, slug):
    """自分のしおりを外す。"""
    # しおりが無くてもエラーにせず、作品ページへ戻す
    Bookmark.objects.filter(user=request.user, work_slug=slug).delete()
    url = reverse('detail', kwargs={'slug': slug})
    return HttpResponseRedirect(url)


@login_required
@require_POST
def delete_fusen(request, pk):
    """自分の付箋だけ削除できる。他人の付箋は削除できない。"""
    fusen = get_object_or_404(Fusen, pk=pk)
    if fusen.user != request.user:
        raise Http404('付箋が見つかりません')
    slug = fusen.work_slug
    fusen.delete()
    url = reverse('detail', kwargs={'slug': slug})
    return HttpResponseRedirect(url + '#fusen')


@login_required
def room(request, slug):
    """通話ルームページ。その作品について「今通話に参加している人」の
    感想を集めて表示し、そこからJitsiの通話ルームへ入れるようにするページ。

    通話は外部のJitsi側で動くため、今ルームに誰がいるかはこのアプリからは
    取得できない。その代わり「参加ボタン方式」で参加中を記録する：
    - 「通話に参加する」ボタン（POST）で自分の参加記録を作る／更新する
    - 「退出する」ボタン（POST）で自分の参加記録を消す
    - 参加から2時間（ROOM_PRESENCE_TTL）たつと自動で参加中扱いをやめる
    感想は初期表示で「参加中の人の感想だけ」に絞り、感想が多いときでも
    その場にいる人の話から会話を始めやすくする。「全員の感想を見る」
    （?show=all）で従来どおり全部も見られる。
    ログイン必須（未ログインならログイン画面へ誘導される）。
    """
    work = get_work_or_404(slug)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'join':
            # 参加記録を作る。すでにある場合は参加日時を今に更新する。
            RoomPresence.objects.update_or_create(
                user=request.user, work_slug=slug,
                defaults={'joined_at': timezone.now()},
            )
        elif action == 'leave':
            RoomPresence.objects.filter(
                user=request.user, work_slug=slug
            ).delete()
        return redirect('room', slug=slug)

    active_presences = list(RoomPresence.active_for(slug))
    participant_ids = [p.user_id for p in active_presences]
    is_participating = request.user.id in participant_ids

    show_all = request.GET.get('show') == 'all'
    impressions = Impression.objects.filter(work_slug=slug)
    if not show_all:
        impressions = impressions.filter(author_id__in=participant_ids)

    return render(request, 'works/room.html', {
        'work': work,
        'impressions': impressions,
        'jitsi_room_url': jitsi_room_url(slug, work['title']),
        'participants': [p.user for p in active_presences],
        'participant_count': len(active_presences),
        'is_participating': is_participating,
        'show_all': show_all,
        'total_impressions': Impression.objects.filter(work_slug=slug).count(),
    })


def attach_work_titles(items):
    """感想・しおり等の work_slug から作品名（ルビ付き）を引けるようにする。"""
    works_by_slug = {w['slug']: w for w in load_works()}
    for item in items:
        work = works_by_slug.get(item.work_slug)
        item.work_title = work['title'] if work else item.work_slug
        item.work_title_ruby = work['title_ruby'] if work else item.work_slug
    return items


def impressions_index(request):
    """全作品の感想一覧ページ（アプリのタブバー「感想」から開く）。
    新しい順に並べ、作品ページへのリンクを付ける。ログイン不要。
    ログイン中は、このページから作品を選んで感想も書ける。"""
    impressions = attach_work_titles(
        list(Impression.objects.select_related('author')[:100])
    )
    return render(request, 'works/impressions.html', {
        'impressions': impressions,
        'form': ImpressionForm(),
        'impression_works': load_works(),
        'impression_form_action': reverse('post_impression_from_index'),
    })


@login_required
@require_POST
def post_impression_from_index(request):
    """みんなの感想ページ（/impressions/）から作品を選んで感想を投稿する。
    検証・保存は作品ページと同じ ImpressionForm を使う
    （文字／手書き／良かった一文。付箋から選ぶは作品ページのみ）。"""
    slug = request.POST.get('work_slug', '')
    work = next((w for w in load_works() if w['slug'] == slug), None)
    if work is None:
        messages.error(request, '感想を書く作品を選んでください。')
        return redirect('impressions')
    form = ImpressionForm(request.POST)
    if form.is_valid():
        form.instance.work_slug = slug
        form.instance.author = request.user
        form.save()
        messages.success(request, '感想を投稿しました。ありがとうございます！')
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    # 一覧は新しい順なので、自分の感想が先頭に見える。
    return redirect('impressions')


def open_narikiri_rooms():
    """募集中・相手決定済みを含む「開いている」なりきり部屋（新しい順）。
    閉じた部屋と24時間たった部屋は除く。"""
    cutoff = timezone.now() - NARIKIRI_ROOM_TTL
    rooms = list(
        NarikiriRoom.objects.filter(closed_at__isnull=True, created_at__gte=cutoff)
        .select_related('host', 'participant')
    )
    return attach_work_titles(rooms)


def rooms_index(request):
    """通話ルーム一覧ページ（アプリのタブバー「電話」から開く）。
    上に「なりきり部屋」（役を指定して相手を募集する部屋）の作成フォームと
    募集中一覧、下に10作品それぞれの通話ルームへの入口を並べる。
    一覧自体はログイン不要だが、部屋の作成・参加はログイン必須。"""
    cutoff = timezone.now() - ROOM_PRESENCE_TTL
    counts = {
        row['work_slug']: row['n']
        for row in RoomPresence.objects.filter(joined_at__gte=cutoff)
        .values('work_slug').annotate(n=Count('id'))
    }
    works = load_works()
    for work in works:
        work['participant_count'] = counts.get(work['slug'], 0)
    narikiri_form = None
    if request.user.is_authenticated:
        narikiri_form = NarikiriRoomForm(
            work_choices=[(w['slug'], f"『{w['title']}』") for w in works]
        )
    return render(request, 'works/rooms.html', {
        'works': works,
        'narikiri_rooms': open_narikiri_rooms(),
        'narikiri_form': narikiri_form,
        'narikiri_characters': NARIKIRI_CHARACTERS,
    })


@login_required
@require_POST
def create_narikiri_room(request):
    """なりきり部屋を作る。作品・自分の役・募集する役・ひとことを受け取る。"""
    works = load_works()
    form = NarikiriRoomForm(
        request.POST,
        work_choices=[(w['slug'], f"『{w['title']}』") for w in works],
    )
    if not form.is_valid():
        messages.error(request, '入力を確認してください。作品と役名は必須です。')
        return redirect('rooms')
    room = NarikiriRoom.objects.create(
        work_slug=form.cleaned_data['work_slug'],
        host=request.user,
        host_role=form.cleaned_data['host_role'],
        wanted_role=form.cleaned_data['wanted_role'],
        note=form.cleaned_data['note'],
        room_key=secrets.token_hex(8),
    )
    messages.success(
        request,
        f"なりきり部屋を作りました。{room.wanted_role}役の相手を募集しています。",
    )
    return redirect('narikiri_room', pk=room.pk)


def narikiri_room_detail(request, pk):
    """なりきり部屋の詳細・待機画面。参加前でも内容は見られる。
    部屋主と参加者が揃ったら、2人だけに通話ボタンを出す。"""
    room = get_object_or_404(
        NarikiriRoom.objects.select_related('host', 'participant'), pk=pk
    )
    attach_work_titles([room])
    user = request.user
    is_host = user.is_authenticated and room.host_id == user.id
    is_participant = user.is_authenticated and room.participant_id == user.id
    can_call = room.is_open and room.participant_id is not None and (
        is_host or is_participant
    )
    return render(request, 'works/narikiri_room.html', {
        'room': room,
        'is_host': is_host,
        'is_participant': is_participant,
        'can_join': room.is_recruiting and user.is_authenticated and not is_host,
        'jitsi_room_url': narikiri_jitsi_url(room, room.work_title) if can_call else '',
    })


@login_required
@require_POST
def join_narikiri_room(request, pk):
    """募集する役で参加する。相手が決まっている部屋・終了した部屋・
    自分の部屋には参加できない（先着1人）。"""
    room = get_object_or_404(NarikiriRoom, pk=pk)
    if room.host_id == request.user.id:
        messages.error(request, '自分の部屋には参加できません。')
    elif not room.is_open:
        messages.error(request, 'この部屋は終了しています。')
    elif room.participant_id is not None:
        messages.error(request, 'この部屋は相手が決まっています。')
    else:
        # 同時に2人が押しても先着1人だけが入れるよう、空いている場合だけ更新する。
        updated = NarikiriRoom.objects.filter(
            pk=pk, participant__isnull=True, closed_at__isnull=True,
        ).update(participant=request.user, joined_at=timezone.now())
        if updated:
            messages.success(
                request, f'{room.wanted_role}役で参加しました。通話へどうぞ。'
            )
        else:
            messages.error(request, 'この部屋は相手が決まっています。')
    return redirect('narikiri_room', pk=pk)


@login_required
@require_POST
def leave_narikiri_room(request, pk):
    """参加者が退出する。部屋は再び募集中に戻る。"""
    room = get_object_or_404(NarikiriRoom, pk=pk)
    if room.participant_id == request.user.id:
        room.participant = None
        room.joined_at = None
        room.save(update_fields=['participant', 'joined_at'])
        messages.success(request, 'なりきり部屋から退出しました。')
    return redirect('narikiri_room', pk=pk)


@login_required
@require_POST
def close_narikiri_room(request, pk):
    """部屋主が部屋を閉じる（募集終了）。"""
    room = get_object_or_404(NarikiriRoom, pk=pk)
    if room.host_id != request.user.id:
        raise Http404('なりきり部屋が見つかりません')
    if room.closed_at is None:
        room.closed_at = timezone.now()
        room.save(update_fields=['closed_at'])
        messages.success(request, 'なりきり部屋を閉じました。')
    return redirect('rooms')


def mypage(request):
    """マイページ（アプリのタブバーから開く）。
    ログイン中は名前・自分の感想・しおりのある作品とログアウトを表示し、
    未ログインならログイン／新規登録への案内を出す。
    Webブラウザから開いても通常ページとして成立する。"""
    my_impressions = []
    my_bookmarks = []
    my_readings = []
    my_narikiri_rooms = []
    if request.user.is_authenticated:
        my_impressions = attach_work_titles(
            list(Impression.objects.filter(author=request.user)[:50])
        )
        my_bookmarks = attach_work_titles(
            list(Bookmark.objects.filter(user=request.user)
                 .order_by('-updated_at'))
        )
        my_readings = attach_work_titles(list(annotated_readings(
            Reading.objects.filter(author=request.user), request.user
        )[:50]))
        my_narikiri_rooms = [
            room for room in open_narikiri_rooms()
            if room.host_id == request.user.id
            or room.participant_id == request.user.id
        ]
    return render(request, 'works/mypage.html', {
        'my_impressions': my_impressions,
        'my_bookmarks': my_bookmarks,
        'my_readings': my_readings,
        'my_narikiri_rooms': my_narikiri_rooms,
    })


def signup(request):
    """ユーザー登録（サインアップ）。登録が終わったらそのままログインする。"""
    if request.method == 'POST':
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('index')
    else:
        form = UserCreationForm()
    return render(request, 'registration/signup.html', {'form': form})


@login_required
@require_POST
def delete_impression(request, pk):
    """自分の感想だけ削除できる。他人の感想は削除できない。"""
    impression = get_object_or_404(Impression, pk=pk)
    if impression.author != request.user:
        raise Http404('感想が見つかりません')
    slug = impression.work_slug
    if impression.handwriting:
        impression.handwriting.delete(save=False)
    impression.delete()
    return redirect('detail', slug=slug)


def service_worker(request):
    """Service Workerをルート（/sw.js）で配信する。
    静的ファイル（/static/）から配信するとスコープが /static/ に
    限られてしまうため、ビュー経由でルートスコープにする。"""
    from django.http import HttpResponse
    from django.template.loader import render_to_string
    body = render_to_string('works/sw.js', {}, request=request)
    res = HttpResponse(body, content_type='application/javascript')
    res['Service-Worker-Allowed'] = '/'
    res['Cache-Control'] = 'no-cache'
    return res


SITE_URL = 'https://ryo06215.pythonanywhere.com'


def robots_txt(request):
    """検索エンジン向けの案内。サイトマップの場所を伝える。"""
    lines = [
        'User-agent: *',
        'Allow: /',
        'Disallow: /mypage/',
        'Disallow: /accounts/',
        'Disallow: /signup/',
        '',
        f'Sitemap: {SITE_URL}/sitemap.xml',
        '',
    ]
    return HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')


def sitemap_xml(request):
    """主要ページのサイトマップ（トップ・作品10ページ・感想・通話）。"""
    from xml.sax.saxutils import escape
    urls = [('/', '1.0'), ('/impressions/', '0.8'), ('/rooms/', '0.8'),
            ('/readings/', '0.8')]
    urls += [(f"/works/{w['slug']}/", '0.9') for w in load_works()]
    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, priority in urls:
        body.append('  <url>')
        body.append(f'    <loc>{escape(SITE_URL + path)}</loc>')
        body.append(f'    <priority>{priority}</priority>')
        body.append('  </url>')
    body.append('</urlset>')
    return HttpResponse('\n'.join(body), content_type='application/xml; charset=utf-8')


def annotated_readings(queryset, user):
    """朗読に「いいね数」と「自分がいいね済みか」を付けて返す。"""
    queryset = queryset.select_related('author').annotate(
        like_count=Count('likes', distinct=True)
    )
    if user.is_authenticated:
        queryset = queryset.annotate(
            liked_by_me=Exists(
                ReadingLike.objects.filter(reading=OuterRef('pk'), user=user)
            )
        )
    return queryset


@login_required
@require_POST
def post_reading(request, slug):
    """朗読を投稿する。音声はブラウザ録音（webm/mp4）でも
    ファイルのアップロードでもよい。形式・大きさはフォームで検証する。"""
    get_work_or_404(slug)
    form = ReadingForm(request.POST, request.FILES)
    if form.is_valid():
        form.instance.work_slug = slug
        form.instance.author = request.user
        form.save()
        messages.success(request, '朗読を投稿しました。ありがとうございます！')
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    url = reverse('detail', kwargs={'slug': slug})
    return HttpResponseRedirect(url + '#roudoku')


@login_required
@require_POST
def toggle_reading_like(request, pk):
    """朗読のいいねを付け外しする（1人1回まで、もう一度押すと取り消し）。"""
    reading = get_object_or_404(Reading, pk=pk)
    like, created = ReadingLike.objects.get_or_create(
        user=request.user, reading=reading
    )
    if not created:
        like.delete()
    # 押したページ（作品ページ／ランキング／マイページ）へ戻る。
    # 外部サイトへのリダイレクトにならないよう、自サイトのパスだけ許可する。
    next_url = request.POST.get('next', '')
    if not next_url.startswith('/') or next_url.startswith('//'):
        next_url = reverse('detail', kwargs={'slug': reading.work_slug}) + '#roudoku'
    return HttpResponseRedirect(next_url)


@login_required
@require_POST
def delete_reading(request, pk):
    """自分の朗読だけ削除できる。音声ファイルも一緒に消す。"""
    reading = get_object_or_404(Reading, pk=pk)
    if reading.author != request.user:
        raise Http404('朗読が見つかりません')
    slug = reading.work_slug
    if reading.audio:
        reading.audio.delete(save=False)
    reading.delete()
    messages.success(request, '朗読を削除しました。')
    next_url = request.POST.get('next', '')
    if not next_url.startswith('/') or next_url.startswith('//'):
        next_url = reverse('detail', kwargs={'slug': slug}) + '#roudoku'
    return HttpResponseRedirect(next_url)


@require_POST
def count_reading_play(request, pk):
    """朗読の再生回数を数える。再生を始めたときにブラウザから呼ばれる。
    同じセッションで同じ朗読を何度も数えないよう、セッションに記録する。"""
    reading = get_object_or_404(Reading, pk=pk)
    counted = request.session.get('counted_reading_plays', [])
    if pk not in counted:
        Reading.objects.filter(pk=pk).update(play_count=F('play_count') + 1)
        counted.append(pk)
        request.session['counted_reading_plays'] = counted[-100:]
        reading.refresh_from_db(fields=['play_count'])
    return JsonResponse({'play_count': reading.play_count})



def roudoku_text(request, slug):
    """朗読録音中に読むための、ルビ付き本文（全文）を部分ごとに返す。

    長編（吾輩は猫である等）の全文を最初からページに入れると重いので、
    作品ページと同じ split_ruby_parts の分割を使い、開いたとき・
    スクロールが下に近づいたときにブラウザが順に読み込む。
    ルビは data/texts_ruby/ の全漢字ルビをそのまま使う（ルビ付き固定）。
    本文は作品ページで公開されているものと同じなのでログイン不要。
    """
    work = get_work_or_404(slug)
    parts = split_ruby_parts_cached(work['file'])
    if not parts or not parts[0][0]:
        # ルビHTMLが無い作品はプレーン本文を段落にして返す（保険）。
        from django.utils.html import escape
        body = load_text_body_cached(work['file']) or ''
        html = ''.join(f'<p>{escape(line)}</p>' for line in load_paragraphs_cached(work['file']))
        parts = [(html, 0)]
    try:
        part_no = int(request.GET.get('part', '1'))
    except ValueError:
        part_no = 1
    part_no = min(max(part_no, 1), len(parts))
    return JsonResponse({
        'title': work['title'],
        'html': parts[part_no - 1][0],
        'part': part_no,
        'part_count': len(parts),
    })


def readings_index(request):
    """全作品横断の朗読ランキングページ（/readings/）。
    既定はいいね数順。?sort=plays で再生回数順、?sort=new で新しい順。"""
    sort = request.GET.get('sort', 'likes')
    if sort not in ('likes', 'plays', 'new'):
        sort = 'likes'
    order = {
        'likes': ('-like_count', '-play_count', '-created_at'),
        'plays': ('-play_count', '-like_count', '-created_at'),
        'new': ('-created_at',),
    }[sort]
    readings = attach_work_titles(list(
        annotated_readings(Reading.objects.all(), request.user)
        .order_by(*order)[:100]
    ))
    for i, reading in enumerate(readings, start=1):
        reading.rank = i
    # このページからも朗読を投稿できるよう、作品一覧と冒頭の目安を渡す。
    works = load_works()
    roudoku_openings = {}
    for w in works:
        try:
            opening = '\n'.join(load_paragraphs_cached(w['file'])[:3])[:400]
        except Exception:
            opening = ''
        roudoku_openings[w['slug']] = {'title': w['title'], 'opening': opening}
    return render(request, 'works/readings.html', {
        'readings': readings,
        'sort': sort,
        'roudoku_works': works,
        'roudoku_openings': roudoku_openings,
        'roudoku_form_action': reverse('post_reading_from_index'),
        'roudoku_form_heading': '🎙 朗読を追加する',
        'roudoku_text_slug': works[0]['slug'] if works else '',
    })


@login_required
@require_POST
def post_reading_from_index(request):
    """朗読ページ（/readings/）から作品を選んで朗読を投稿する。
    検証・保存は作品ページの post_reading と同じ ReadingForm を使う。"""
    slug = request.POST.get('work_slug', '')
    work = next((w for w in load_works() if w['slug'] == slug), None)
    if work is None:
        messages.error(request, '朗読する作品を選んでください。')
        return HttpResponseRedirect(reverse('readings'))
    form = ReadingForm(request.POST, request.FILES)
    if form.is_valid():
        form.instance.work_slug = slug
        form.instance.author = request.user
        form.save()
        messages.success(request, '朗読を投稿しました。ありがとうございます！')
        # 自分の朗読が先頭に見えるよう、新しい順で戻る。
        return HttpResponseRedirect(reverse('readings') + '?sort=new')
    for errors in form.errors.values():
        for error in errors:
            messages.error(request, error)
    return HttpResponseRedirect(reverse('readings'))
