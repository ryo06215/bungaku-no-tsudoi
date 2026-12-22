from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Impression(models.Model):
    """作品への感想。作品は slug（data/works.csv と同じ値）で紐づける。"""

    work_slug = models.CharField('作品', max_length=50, db_index=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name='投稿者'
    )
    # 文字の感想。手書き画像だけの投稿もできるよう空でもよい
    # （どちらか一方は必須、という確認はフォーム側で行う）。
    body = models.TextField('感想', max_length=1000, blank=True, default='')
    # 紙に書いた感想を撮って文字だけ抜き取ったPNG（透明背景）。
    # ImageField は Pillow が必要になるため、形式チェックを自前で行う
    # FileField にしている（PythonAnywhere 無料プランでもそのまま動く）。
    handwriting = models.FileField(
        '手書きの感想', upload_to='tegaki/%Y/%m/', blank=True, null=True
    )
    # 心に残った「良かった一文」。任意入力で、空の感想は従来通り表示する。
    favorite_line = models.CharField(
        '良かった一文', max_length=200, blank=True, default=''
    )
    created_at = models.DateTimeField('投稿日時', auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = '感想'
        verbose_name_plural = '感想'

    def __str__(self):
        return f'{self.work_slug} / {self.author} / {self.body[:30]}'


# 通話ルームの「参加中」が有効な時間。参加ボタンを押してからこの時間が
# たつと、レコードが残っていても「参加中」とは扱わない（押し忘れ対策）。
ROOM_PRESENCE_TTL = timedelta(hours=2)


class RoomPresence(models.Model):
    """通話ルームへの参加記録。「通話に参加する」ボタンで作られ、
    「退出する」ボタンで消える。作品は slug で紐づける。

    通話そのものは外部のJitsiで動くため、実際に誰が入室しているかは
    アプリからは分からない。あくまでボタン操作をもとにした記録で、
    Jitsiと自動で連動するものではない。
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        verbose_name='ユーザー', related_name='room_presences',
    )
    work_slug = models.CharField('作品', max_length=50, db_index=True)
    joined_at = models.DateTimeField('参加日時', default=timezone.now)

    class Meta:
        ordering = ['joined_at']
        verbose_name = '通話ルーム参加記録'
        verbose_name_plural = '通話ルーム参加記録'
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'work_slug'], name='unique_user_work_presence'
            ),
        ]

    def __str__(self):
        return f'{self.work_slug} / {self.user} / {self.joined_at:%Y-%m-%d %H:%M}'

    @property
    def is_active(self):
        """参加から ROOM_PRESENCE_TTL 以内なら「参加中」扱い。"""
        return self.joined_at >= timezone.now() - ROOM_PRESENCE_TTL

    @classmethod
    def active_for(cls, work_slug):
        """その作品で今「参加中」の記録だけを返す（期限切れは除外）。"""
        cutoff = timezone.now() - ROOM_PRESENCE_TTL
        return (
            cls.objects.filter(work_slug=work_slug, joined_at__gte=cutoff)
            .select_related('user')
            .order_by('joined_at')
        )


class Fusen(models.Model):
    """付箋。ログイン中のユーザーが、作品本文の段落（行）に付けられる
    しおり＋メモ。本文の段落は「空行を除いた行の番号」（line_index）で指す。
    この番号は、本文テキストの行とルビHTMLの段落（<br>区切り）が
    全作品で1対1に対応することを確認済み（scripts/make_ruby.py 参照）。
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        verbose_name='ユーザー', related_name='fusens',
    )
    work_slug = models.CharField('作品', max_length=50, db_index=True)
    line_index = models.PositiveIntegerField('段落番号')
    memo = models.TextField('メモ', max_length=300, blank=True)
    created_at = models.DateTimeField('作成日時', auto_now_add=True)

    class Meta:
        ordering = ['line_index', 'created_at']
        verbose_name = '付箋'
        verbose_name_plural = '付箋'

    def __str__(self):
        return f'{self.work_slug} / {self.user} / {self.line_index}行目'


class Bookmark(models.Model):
    """しおり。ユーザーが作品ごとに1つだけ挟める「ここまで読んだ」の印。
    付箋（複数付けられてメモも書ける）とは別に、どこまで読んだかが
    分かるようにするためのもの。挟み直すと新しい位置に移る。"""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        verbose_name='ユーザー', related_name='bookmarks',
    )
    work_slug = models.CharField('作品', max_length=50, db_index=True)
    line_index = models.PositiveIntegerField('段落番号')
    updated_at = models.DateTimeField('更新日時', auto_now=True)

    class Meta:
        verbose_name = 'しおり'
        verbose_name_plural = 'しおり'
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'work_slug'],
                name='bookmark_unique_user_work',
            ),
        ]

    def __str__(self):
        return f'{self.work_slug} / {self.user} / {self.line_index}行目'


class Reading(models.Model):
    """みんなの朗読。利用者が作品を音読して投稿した音声。
    作品は slug で紐づける。音声は media/readings/ 配下に保存し、
    配信は手書き画像と同じく config/urls.py の media パターンで行う
    （PythonAnywhere 無料プランでも追加設定なしに再生できる）。
    形式はブラウザ録音で webm（Chrome）/ mp4（iOS Safari）、
    アップロードで mp3 / m4a / ogg / wav などがありうるため、
    FileField にして形式チェックはフォーム側で行う。"""

    work_slug = models.CharField('作品', max_length=50, db_index=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        verbose_name='投稿者', related_name='readings',
    )
    title = models.CharField(
        'タイトル・ひとこと', max_length=100, blank=True, default=''
    )
    audio = models.FileField('朗読の音声', upload_to='readings/%Y/%m/')
    # 長さ（秒）。ブラウザ側で測れたときだけ入る（目安表示用）。
    duration_seconds = models.PositiveIntegerField(
        '長さ（秒）', null=True, blank=True
    )
    play_count = models.PositiveIntegerField('再生回数', default=0)
    created_at = models.DateTimeField('投稿日時', auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = '朗読'
        verbose_name_plural = '朗読'

    def __str__(self):
        return f'{self.work_slug} / {self.author} / {self.title or "朗読"}'

    @property
    def duration_label(self):
        """「3分25秒」のような表示。長さが分からなければ空文字。"""
        if not self.duration_seconds:
            return ''
        minutes, seconds = divmod(self.duration_seconds, 60)
        if minutes:
            return f'{minutes}分{seconds:02d}秒'
        return f'{seconds}秒'


class ReadingLike(models.Model):
    """朗読への「いいね」。1人が同じ朗読に付けられるのは1回だけ。
    もう一度押すと取り消せる（ビュー側で付け外しする）。"""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        verbose_name='ユーザー', related_name='reading_likes',
    )
    reading = models.ForeignKey(
        Reading, on_delete=models.CASCADE,
        verbose_name='朗読', related_name='likes',
    )
    created_at = models.DateTimeField('いいね日時', auto_now_add=True)

    class Meta:
        verbose_name = '朗読のいいね'
        verbose_name_plural = '朗読のいいね'
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'reading'], name='reading_like_unique_user_reading'
            ),
        ]

    def __str__(self):
        return f'{self.user} -> {self.reading}'


# なりきり部屋の募集が有効な時間。作成からこの時間がたつと、
# 閉じ忘れていても一覧から消えて「終了」扱いになる。
NARIKIRI_ROOM_TTL = timedelta(hours=24)


class NarikiriRoom(models.Model):
    """なりきり部屋。部屋主が「自分はメロスをやるので、
    セリヌンティウス役を募集」のように役を指定して相手を募る部屋。

    相手（参加者）が決まったら、部屋主と参加者の2人で
    専用のJitsi通話（部屋ごとに一意のルーム名）に入れる。
    参加者は1人までで、退出すると再び募集中に戻る。
    部屋主が閉じるか、作成から24時間たつと終了扱い。
    """

    work_slug = models.CharField('作品', max_length=50, db_index=True)
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        verbose_name='部屋主', related_name='narikiri_rooms',
    )
    host_role = models.CharField('部屋主の役', max_length=50)
    wanted_role = models.CharField('募集する役', max_length=50)
    note = models.CharField('ひとこと', max_length=200, blank=True, default='')
    participant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        verbose_name='参加者', related_name='joined_narikiri_rooms',
        null=True, blank=True,
    )
    joined_at = models.DateTimeField('参加日時', null=True, blank=True)
    # Jitsiルーム名に使う推測しにくい文字列（部屋ごとに一意）。
    room_key = models.CharField('通話ルームキー', max_length=32, unique=True)
    created_at = models.DateTimeField('作成日時', auto_now_add=True)
    closed_at = models.DateTimeField('終了日時', null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'なりきり部屋'
        verbose_name_plural = 'なりきり部屋'

    def __str__(self):
        return f'{self.work_slug} / {self.host_role}×{self.wanted_role} / {self.host}'

    @property
    def is_expired(self):
        return self.created_at < timezone.now() - NARIKIRI_ROOM_TTL

    @property
    def is_open(self):
        """募集中（閉じておらず、期限切れでもない）かどうか。"""
        return self.closed_at is None and not self.is_expired

    @property
    def is_recruiting(self):
        """相手がまだ決まっていない募集中の状態かどうか。"""
        return self.is_open and self.participant_id is None
