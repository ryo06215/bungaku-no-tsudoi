from django import forms

from .models import Impression


class ImpressionForm(forms.ModelForm):
    """感想の投稿フォーム。本文は1000字まで。"""

    class Meta:
        model = Impression
        fields = ['body']
        widgets = {
            'body': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 4,
                    'maxlength': 1000,
                    'placeholder': 'この作品を読んで、どう思いましたか？（1000字まで）',
                }
            ),
        }
        labels = {'body': '感想を書く'}
