import base64
import binascii
import struct

from django import forms
from django.core.files.base import ContentFile

from .models import Impression, Reading

# 手書きPNGの上限。ブラウザ側で長辺1200pxに縮小してから送るので、
# 通常は数百KBに収まる。大きすぎるものは受け付けない。
TEGAKI_MAX_BYTES = 2 * 1024 * 1024
TEGAKI_MAX_DIMENSION = 2000
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def decode_tegaki_png(data_url):
    """ブラウザ側Canvasが作ったPNG（data URL）を検証して bytes を返す。

    形式（PNG署名）・サイズ・画像の縦横（IHDR）を確認し、
    おかしなものは ValidationError にする。
    """
    if not data_url:
        return None
    prefix = 'data:image/png;base64,'
    if not data_url.startswith(prefix):
        raise forms.ValidationError('手書きの画像を読み取れませんでした。もう一度撮り直してください。')
    try:
        raw = base64.b64decode(data_url[len(prefix):], validate=True)
    except (binascii.Error, ValueError):
        raise forms.ValidationError('手書きの画像を読み取れませんでした。もう一度撮り直してください。')
    if len(raw) > TEGAKI_MAX_BYTES:
        raise forms.ValidationError('手書きの画像が大きすぎます。文字の部分だけを撮ってください。')
    if not raw.startswith(PNG_SIGNATURE) or len(raw) < 24 or raw[12:16] != b'IHDR':
        raise forms.ValidationError('手書きの画像の形式が正しくありません。')
    width, height = struct.unpack('>II', raw[16:24])
    if not (0 < width <= TEGAKI_MAX_DIMENSION and 0 < height <= TEGAKI_MAX_DIMENSION):
        raise forms.ValidationError('手書きの画像が大きすぎます。文字の部分だけを撮ってください。')
    return raw


class ImpressionForm(forms.ModelForm):
    """感想の投稿フォーム。

    文字の感想（1000字まで）と、紙に書いて撮った手書き画像の
    どちらか一方（両方でもよい）で投稿できる。
    「良かった一文」は任意で、200字まで。
    """

    # 手書き画像はブラウザ側で文字だけ抜き取ったPNGを data URL で受け取る。
    handwriting_data = forms.CharField(
        required=False, widget=forms.HiddenInput,
    )

    class Meta:
        model = Impression
        fields = ['body', 'favorite_line']
        widgets = {
            'body': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 4,
                    'maxlength': 1000,
                    'placeholder': 'この作品を読んで、どう思いましたか？（1000字まで）',
                }
            ),
            'favorite_line': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'maxlength': 200,
                    'placeholder': '心に残った一文があれば、ここに書けます（任意・200字まで）',
                }
            ),
        }
        labels = {'body': '感想を書く', 'favorite_line': '良かった一文（任意）'}

    def clean_handwriting_data(self):
        return decode_tegaki_png(self.cleaned_data.get('handwriting_data', ''))

    def clean(self):
        cleaned = super().clean()
        body = (cleaned.get('body') or '').strip()
        cleaned['body'] = body
        if not body and not cleaned.get('handwriting_data'):
            raise forms.ValidationError(
                '感想を文字で書くか、紙に書いて撮ってください。'
            )
        return cleaned

    def save(self, commit=True):
        impression = super().save(commit=False)
        raw = self.cleaned_data.get('handwriting_data')
        if raw:
            # ファイル名は投稿者と作品から作る（元の写真の名前は使わない）。
            name = f'tegaki-{impression.work_slug}-{impression.author_id}.png'
            impression.handwriting.save(name, ContentFile(raw), save=False)
        if commit:
            impression.save()
        return impression


# 朗読音声の上限。10分程度の録音でも収まるよう20MBまで受け付ける。
READING_MAX_BYTES = 20 * 1024 * 1024
READING_MAX_SECONDS = 10 * 60
# 受け付ける音声形式。ブラウザ録音は webm（Chrome）/ mp4（iOS Safari）、
# アップロードは mp3 / m4a / ogg / wav / aac を想定する。
READING_EXTENSIONS = {'.mp3', '.m4a', '.mp4', '.webm', '.ogg', '.wav', '.aac'}


def _looks_like_audio(head, ext):
    """ファイル先頭のバイト列（マジックナンバー）で音声らしいか確かめる。
    拡張子だけを信じると、名前を変えただけの別ファイルを通してしまうため。"""
    if ext == '.webm':
        return head.startswith(b'\x1a\x45\xdf\xa3')  # EBML（webm/matroska）
    if ext in ('.mp4', '.m4a'):
        return len(head) >= 8 and head[4:8] == b'ftyp'
    if ext == '.ogg':
        return head.startswith(b'OggS')
    if ext == '.wav':
        return head.startswith(b'RIFF') and head[8:12] == b'WAVE'
    if ext == '.mp3':
        return head.startswith(b'ID3') or (
            len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0
        )
    if ext == '.aac':
        return len(head) >= 2 and head[0] == 0xFF and head[1] & 0xF6 in (0xF0, 0xF8)
    return False


class ReadingForm(forms.ModelForm):
    """朗読の投稿フォーム。音声ファイル（録音したもの／アップロード）と
    任意のタイトル・ひとこと。長さはブラウザ側で測れたときだけ送られる。"""

    class Meta:
        model = Reading
        fields = ['title', 'audio', 'duration_seconds']
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'maxlength': 100,
                'placeholder': '例：羅生門 冒頭（任意・100字まで）',
            }),
            'duration_seconds': forms.HiddenInput,
        }
        labels = {'title': 'タイトル・ひとこと（任意）', 'audio': '朗読の音声'}

    def clean_audio(self):
        audio = self.cleaned_data.get('audio')
        if not audio:
            raise forms.ValidationError('録音するか、音声ファイルを選んでください。')
        if audio.size > READING_MAX_BYTES:
            raise forms.ValidationError(
                '音声ファイルが大きすぎます（20MBまで）。10分以内の朗読にしてください。'
            )
        name = (audio.name or '').lower()
        ext = '.' + name.rsplit('.', 1)[-1] if '.' in name else ''
        if ext not in READING_EXTENSIONS:
            raise forms.ValidationError(
                '対応していない形式です。mp3・m4a・mp4・webm・ogg・wav・aac の音声を選んでください。'
            )
        head = audio.read(16)
        audio.seek(0)
        if not _looks_like_audio(head, ext):
            raise forms.ValidationError('音声ファイルとして読み取れませんでした。別のファイルでお試しください。')
        return audio

    def clean_duration_seconds(self):
        seconds = self.cleaned_data.get('duration_seconds')
        if seconds is not None and seconds > READING_MAX_SECONDS:
            raise forms.ValidationError('朗読は10分以内にしてください。')
        return seconds


class NarikiriRoomForm(forms.Form):
    """なりきり部屋の作成フォーム。作品の選択肢はビュー側で渡す
    （作品一覧は data/works.csv が正で、モデルには持たないため）。"""

    work_slug = forms.ChoiceField(label='作品')
    host_role = forms.CharField(
        label='自分が演じる役', max_length=50,
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'maxlength': 50,
            'placeholder': '例：メロス', 'id': 'narikiri-host-role',
        }),
    )
    wanted_role = forms.CharField(
        label='募集する役', max_length=50,
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'maxlength': 50,
            'placeholder': '例：セリヌンティウス', 'id': 'narikiri-wanted-role',
        }),
    )
    note = forms.CharField(
        label='ひとこと（任意）', max_length=200, required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'maxlength': 200,
            'placeholder': '例：夕日の場面をやりたい（任意・200字まで）',
        }),
    )

    def __init__(self, *args, work_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['work_slug'].choices = list(work_choices)
        self.fields['work_slug'].widget.attrs.update({
            'class': 'form-select', 'id': 'narikiri-work',
        })

    def clean_host_role(self):
        return self.cleaned_data['host_role'].strip()

    def clean_wanted_role(self):
        return self.cleaned_data['wanted_role'].strip()

    def clean_note(self):
        return (self.cleaned_data.get('note') or '').strip()
