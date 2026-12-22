# バベルの図書館リンクメーカー

the-library.ls8h.com の本リンクを、文章や画像から作る Windows 用 GUI アプリ。

## できること

- 文章から作る: 英小文字・ピリオド・カンマ・コロン・空白の文章を、その文章から始まる本のリンクにする。231文字までは短い形式、それ以上は長い形式。末尾空白の自動追加つき。
- 画像から作る: 画像を濃淡アスキーアート (9段階) またはモノクロ (o一色) にして1ページ目に置く。絵の後ろに文章を続けることもできる。
- リンクを読む: 本リンクから本文を取り出す。

長い形式のリンクは p 形式で出す。ブラウザで開くとサイトが短い z 形式に書き換える。

## 使い方 (exe化)

Windows で `build_windows.bat` をダブルクリックすると、`dist\library-link-maker.exe` ができる。Python 3 が必要 (初回だけ PyInstaller と Pillow を入れる)。

## 使い方 (そのまま実行)

```
pip install pillow numpy
python app.py
```

## ファイル

- `app.py` GUI 本体
- `library_url.py` 符号化・復号 (the-library スキルと共通)
- `image_to_book.py` 画像→アスキーアート変換
