import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from django.db.models import Count

from .forms import ImpressionForm
from .models import ROOM_PRESENCE_TTL, Bookmark, Fusen, Impression, RoomPresence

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


RUBY_TITLES_JSON = settings.DATA_DIR / 'ruby_titles.json'
RUBY_TEXTS_DIR = settings.DATA_DIR / 'texts_ruby'


@lru_cache(maxsize=1)
def load_ruby_titles():
    """タイトルのルビHTML（scripts/make_ruby.py で事前生成）。なければ空。"""
    try:
        return json.loads(RUBY_TITLES_JSON.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def load_ruby_body(work):
    """本文のルビHTML（事前生成済み）。なければ None（通常表示にフォールバック）。"""
    path = RUBY_TEXTS_DIR / (Path(work['file']).stem + '.html')
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return None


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


def index(request):
    """作品一覧ページ。"""
    works = load_works()
    return render(request, 'works/index.html', {'works': works})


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
            impression = form.save(commit=False)
            impression.work_slug = slug
            impression.author = request.user
            impression.save()
            return redirect('detail', slug=slug)
    else:
        form = ImpressionForm()

    text_path = TEXTS_DIR / work['file']
    body = text_path.read_text(encoding='utf-8') if text_path.exists() else None

    impressions = Impression.objects.filter(work_slug=slug)

    # 付箋（ログイン中のユーザー本人のものだけ）。一覧には段落の冒頭も出す。
    fusens = []
    bookmark = None
    if request.user.is_authenticated and body:
        paragraphs = split_paragraphs(body)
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

    return render(request, 'works/detail.html', {
        'work': work,
        'body': body,
        'body_ruby': load_ruby_body(work),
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
    text_path = TEXTS_DIR / work['file']
    body = text_path.read_text(encoding='utf-8') if text_path.exists() else ''
    paragraphs = split_paragraphs(body)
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
    text_path = TEXTS_DIR / work['file']
    body = text_path.read_text(encoding='utf-8') if text_path.exists() else ''
    paragraphs = split_paragraphs(body)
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
    bookmark = get_object_or_404(Bookmark, user=request.user, work_slug=slug)
    bookmark.delete()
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
    新しい順に並べ、作品ページへのリンクを付ける。ログイン不要。"""
    impressions = attach_work_titles(
        list(Impression.objects.select_related('author')[:100])
    )
    return render(request, 'works/impressions.html', {
        'impressions': impressions,
    })


def rooms_index(request):
    """通話ルーム一覧ページ（アプリのタブバー「電話」から開く）。
    10作品それぞれの通話ルームへの入口を並べ、今「参加中」の人数も出す。
    一覧自体はログイン不要だが、ルームへの入室は従来どおりログイン必須。
    Webブラウザから開いても通常ページとして成立する。"""
    cutoff = timezone.now() - ROOM_PRESENCE_TTL
    counts = {
        row['work_slug']: row['n']
        for row in RoomPresence.objects.filter(joined_at__gte=cutoff)
        .values('work_slug').annotate(n=Count('id'))
    }
    works = load_works()
    for work in works:
        work['participant_count'] = counts.get(work['slug'], 0)
    return render(request, 'works/rooms.html', {'works': works})


def mypage(request):
    """マイページ（アプリのタブバーから開く）。
    ログイン中は名前・自分の感想・しおりのある作品とログアウトを表示し、
    未ログインならログイン／新規登録への案内を出す。
    Webブラウザから開いても通常ページとして成立する。"""
    my_impressions = []
    my_bookmarks = []
    if request.user.is_authenticated:
        my_impressions = attach_work_titles(
            list(Impression.objects.filter(author=request.user)[:50])
        )
        my_bookmarks = attach_work_titles(
            list(Bookmark.objects.filter(user=request.user)
                 .order_by('-updated_at'))
        )
    return render(request, 'works/mypage.html', {
        'my_impressions': my_impressions,
        'my_bookmarks': my_bookmarks,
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
    urls = [('/', '1.0'), ('/impressions/', '0.8'), ('/rooms/', '0.8')]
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
