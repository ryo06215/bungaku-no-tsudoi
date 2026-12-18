from django import forms

from .models import Impression


class ImpressionForm(forms.ModelForm):
    """感想の投稿フォーム。本文は1000字まで必須。
    「良かった一文」は任意で、200字まで。"""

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
