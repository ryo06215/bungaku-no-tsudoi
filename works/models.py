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
    body = models.TextField('感想', max_length=1000)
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
