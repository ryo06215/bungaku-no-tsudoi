# 「文学の集い」をネットに公開する手順（PythonAnywhere 無料プラン）

この手順書では、Djangoアプリ「文学の集い」を **PythonAnywhere** というサービスに置いて、
誰でもブラウザから開けるようにします。

公開できると、URLは次の形になります。

```
https://<ユーザー名>.pythonanywhere.com
```

学校のパソコンにデータを残せなくても、アプリもデータ（アカウント・感想）も
PythonAnywhere側に置かれるので、自分のパソコンがなくても大丈夫です。

作業は大きく4ステップです。

1. PythonAnywhereにアカウントを作る
2. 黒い画面（Bashコンソール）でコードを持ってきて準備する
3. Webタブで「Webアプリ」を作って設定する
4. Reloadして開く

---

## ステップ0：その前に（GitHubに最新版があるか確認）

PythonAnywhereへは、GitHubからコードを持ってきます。
ローカルで直したものがある場合は、先にVS Code側で次の3つを済ませておいてください。

```bash
git add .
git commit -m "変更の内容"
git push
```

リポジトリ： https://github.com/ryo06215/bungaku-no-tsudoi

---

## ステップ1：PythonAnywhereにアカウント登録

1. ブラウザで https://www.pythonanywhere.com を開きます。
2. 「Pricing & signup」などから登録画面へ進み、無料のプラン（「Beginner」/ Free）を選びます
   （画面の表示に合わせて進んでください）。
3. **ユーザー名を決めます。これがそのままサイトのURLになります**
   （例：ユーザー名を `ryo06215` にすると `https://ryo06215.pythonanywhere.com` ）。
   ユーザー名は後から変えられないので、よく考えて決めてください。
   GitHubと同じ名前が空いていれば、それにすると覚えやすいです。
4. メールアドレスとパスワードを登録します。確認メールが届いたら、案内に沿って確認を済ませてください。
5. ログインできたら、ダッシュボード（Dashboard）の画面が出ればOKです。

---

## ステップ2：Bashコンソールでコードの準備

上のメニューから **「Consoles」** を開き、Bashコンソールを新しく始めてください
（「Start a new console」の一覧に Bash があるので、それを選びます）。
黒い画面が出たら、次のコマンドを1行ずつ打っていきます。

### 2-1. GitHubからコードを持ってくる

```bash
git clone https://github.com/ryo06215/bungaku-no-tsudoi.git
cd bungaku-no-tsudoi
ls
```

`ls` で `manage.py` や `works`、`data` などが見えれば成功です。
（フォルダ名はリポジトリ名の `bungaku-no-tsudoi` になります）

### 2-2. Pythonのバージョンを確認する

```bash
python3 --version
```

出てきたバージョン（例：Python 3.10.x など）をメモしておいてください。
ステップ3でWebアプリを作るときに、同じバージョンを選びます。

### 2-3. 仮想環境を作ってDjangoを入れる

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

行の先頭に `(venv)` と出ていれば、仮想環境に入れています。
`pip install` は少し時間がかかります。エラーなく終わればOKです。

### 2-4. データベースと静的ファイルの準備

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

- `migrate` … アカウントや感想を保存するデータベース（db.sqlite3）を作ります。
- `collectstatic` … 管理画面のCSSなどを `staticfiles` フォルダに集めます。公開時に必要です。

どちらもエラーなく終われば、コンソールでの作業はいったん完了です。

> 管理画面（/admin/）も使いたい場合は、ここで管理者アカウントを作れます（任意）。
> ```bash
> python manage.py createsuperuser
> ```

---

## ステップ3：WebタブでWebアプリを作る

上のメニューから **「Web」** タブを開きます。

1. **「Add a new web app」** を押します。
2. ドメインの確認画面が出たら、そのまま「Next」に進みます
   （あなたのURLは `<ユーザー名>.pythonanywhere.com` です）。
3. フレームワークの選択画面では、Djangoの自動設定ではなく
   **「Manual configuration」** を選びます。
4. Pythonのバージョンは、ステップ2-2でメモしたものと同じものを選んで「Next」に進みます。
5. Webアプリが作られると、その設定ページが開きます。ここで次の3つを設定します。

### 3-1. Virtualenv（仮想環境）のパス

「Virtualenv」という欄に、次のパスを入れて保存（チェックマークや Enter）します。
`<ユーザー名>` は自分のPythonAnywhereのユーザー名に置き換えてください。

```
/home/<ユーザー名>/bungaku-no-tsudoi/venv
```

### 3-2. WSGIファイルの書き換え

「Code」の欄にある **WSGI configuration file** のリンク
（ `/var/www/<ユーザー名>_pythonanywhere_com_wsgi.py` のような名前）をクリックすると、
ファイルの編集画面が開きます。**中身を全部消して**、次のコードに置き換えてください。
`<ユーザー名>` は自分のユーザー名に置き換えます。

```python
import os
import sys

# プロジェクトの場所
path = '/home/<ユーザー名>/bungaku-no-tsudoi'
if path not in sys.path:
    sys.path.append(path)

# Djangoの設定ファイルを指定
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
```

書き換えたら、保存ボタン（Save）を押します。

### 3-3. Static files（静的ファイル）の設定

Webタブの設定ページの **「Static files」** の欄で、1行追加します。

| 項目 | 入れる内容 |
|---|---|
| URL | `/static/` |
| Directory | `/home/<ユーザー名>/bungaku-no-tsudoi/staticfiles` |

これで、管理画面のCSSなどが正しく表示されるようになります。

---

## ステップ4：Reloadして開く

1. Webタブの設定ページの上の方にある緑色の **「Reload」** ボタンを押します。
2. ブラウザで自分のURLを開きます。

```
https://<ユーザー名>.pythonanywhere.com
```

作品一覧ページが表示されれば、公開成功です！
あとはサイト右上の「新規登録」からアカウントを作って、感想や通話ルームページを試してください。

---

## うまくいかないとき

- **エラー画面（Something went wrong など）が出る**
  Webタブの設定ページにある **Error log**（ログファイルのリンク）を開いて、
  一番下のほうにある最新のエラーを見てください。原因のほとんどはそこに書いてあります。
  エラーを見たら、設定を直してもう一度「Reload」を押します。
- **よくある原因**
  - Reloadを押し忘れている（設定を変えたら毎回Reloadが必要です）
  - Virtualenvのパスや、WSGIファイル内のパスのユーザー名が間違っている
  - Static filesの設定忘れ（この場合、ページは出るけど管理画面の見た目が崩れます）
  - コードを直したのに `git pull` をしていない（ステップ「更新のしかた」を見てください）
- **最初のアクセスが少し遅い** ことがありますが、異常ではありません。

---

## 更新のしかた（コードを直したら）

1. ローカル（VS Code）で変更をGitHubへ送ります。

```bash
git add .
git commit -m "変更の内容"
git push
```

2. PythonAnywhereのBashコンソールで、新しいコードを取り込みます。

```bash
cd ~/bungaku-no-tsudoi
git pull
source venv/bin/activate
python manage.py migrate
python manage.py collectstatic --noinput
```

（`migrate` と `collectstatic` は、変更がないときは打っても問題ありません）

3. Webタブで **「Reload」** を押します。

---

## 知っておくこと（大事な注意）

- **無料プランは約1か月ごとに延長が必要です。**
  Webタブに **「Run until 1 month from today」** という
  延長ボタンが表示されるので、それを押せば無料のまま約1か月延びます。
  期限の1週間前にメールでお知らせが来ます。
  押し忘れて期限切れになるとサイトが止まってしまうので、ときどきWebタブを見てください。
  （2026-12-04に実際にデプロイして確認：公開時の期限は2027-01-04でした）
- **データはPythonAnywhere側に残ります。**
  アカウント・感想・通話の参加記録は、PythonAnywhere上の `db.sqlite3` に保存されます。
  学校のパソコンを初期化しても消えません。
  逆に、PythonAnywhere上でプロジェクトのフォルダを消すとデータも消えるので、注意してください。
- ローカルのパソコンで作ったアカウントや感想は、PythonAnywhere側とは別物です
  （データベースが別なので、公開後にあらためて登録し直してください）。
- 無料プランでは、コンソールからアクセスできる外部サイトに制限がありますが、
  この手順で使う GitHub からの取得や `pip install` は問題なく使えます。
- 今は試作品段階の設定（`DEBUG = True` など）のまま公開します。
  本格的に運用するときは、`config/settings.py` の注意書きにあるとおり、
  `SECRET_KEY` の変更と `DEBUG = False` への切り替えが必要です。
