#!/usr/bin/env python3
"""バベルの図書館リンクメーカー (Windows desktop GUI).

文章や画像から the-library.ls8h.com の本リンクを作る。
- 文章: そのまま (英字・記号) か、ローマ字変換済みの文章を貼る
- 画像: 濃淡アスキーアートにして1ページ目に置く。後ろに文章も続けられる
- 復号: リンクから本文を取り出す
"""
import datetime
import json
import os
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import webbrowser

import library_url as lib
import image_to_book as img


def prepare_text(text, trailing_space=True):
    if "\n" in text:
        # Multi-line input (ASCII art): pad each line to the 80-char
        # page width so rows do not shift and collapse the shape.
        # Lines longer than 80 wrap to the next page row: pad to a
        # multiple of 80 instead of truncating.
        text = "".join(
            line.ljust(((len(line) + 79) // 80 or 1) * 80)
            for line in text.split("\n"))
        trailing_space = False
    if trailing_space and not text.endswith(" "):
        text = text + " "
    return text


def encode_text(text, trailing_space=True):
    text = prepare_text(text, trailing_space)
    if len(text) <= 231:
        return lib.make_book_starting_with(text)["url"]
    return lib.make_vector_book(text, payload="p")["url"]


def verify_roundtrip(url, expected, limit=6400):
    """True if decoding url reproduces the start of expected.

    Compare against the normalized text the book actually holds
    (uppercase and full-width fold down, characters outside the
    alphabet drop), so such input does not read as a mismatch.
    Check up to two pages: image art is centered on page 1 behind
    hundreds of leading spaces, so a short head check would pass
    even if the art itself were broken.
    """
    check = lib.normalize(expected, limit=limit)
    if not check:
        return False
    result = lib._decode_any(url)
    if result.get("form") == "vector":
        pages = (len(check) + 3199) // 3200
        decoded = "".join(
            lib.vector_page_text(result["coords"], result["book_id"], p,
                                 result["head"], result["digits"],
                                 result["start"])
            for p in range(1, pages + 1))
    else:
        decoded = result.get("page") or ""
    return decoded.startswith(check)


def _is_ledger_entry(entry):
    return (isinstance(entry, dict)
            and isinstance(entry.get("url"), str)
            and bool(entry["url"]))


def parse_ledger_lines(lines):
    """Parse ledger JSONL, skipping broken lines instead of losing
    every entry after the first bad one. Returns (entries, skipped).
    """
    entries = []
    skipped = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            skipped += 1
            continue
        if _is_ledger_entry(entry):
            entries.append(entry)
        else:
            skipped += 1
    return entries, skipped


def merge_ledger_entries(existing, imported):
    """Append imported entries, skipping invalid ones and exact
    duplicates (same at/title/url), so re-importing the same export
    does not double the ledger. The same URL recorded at a different
    time or under a different title stays a separate entry.
    Returns (entries, added, skipped).
    """
    def key(entry):
        return json.dumps(
            [entry.get("at", ""), entry.get("title", ""), entry["url"]],
            ensure_ascii=False, sort_keys=True)

    seen = {key(e) for e in existing if _is_ledger_entry(e)}
    entries = list(existing)
    added = skipped = 0
    for entry in imported:
        if not _is_ledger_entry(entry) or key(entry) in seen:
            skipped += 1
            continue
        seen.add(key(entry))
        entries.append(entry)
        added += 1
    return entries, added, skipped


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("バベルの図書館リンクメーカー")
        self.geometry("960x780")
        self.image_path = None
        self.art_text = ""

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self._text_tab(nb)
        self._image_tab(nb)
        self._decode_tab(nb)
        self._ledger_tab(nb)

        frame = ttk.Frame(self)
        frame.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Label(frame, text="リンク:").pack(anchor="w")
        # Multi-line so long URLs wrap and stay fully visible/selectable.
        self.url_text = tk.Text(frame, height=4, wrap="char")
        self.url_text.pack(fill="x", pady=4)
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Button(row, text="コピー", command=self._copy).pack(side="left")
        ttk.Button(row, text="ブラウザで開く",
                   command=self._open).pack(side="left", padx=4)
        self.url_len = ttk.Label(row, text="")
        self.url_len.pack(side="left", padx=8)

    def _text_tab(self, nb):
        tab = ttk.Frame(nb)
        nb.add(tab, text="文章から作る")
        ttk.Label(tab, text="日本語 (漢字・かな)。ローマ字に変換して下の欄へ入れる"
                  ).pack(anchor="w", padx=8, pady=4)
        self.jp_input = tk.Text(tab, height=6, wrap="word")
        self.jp_input.pack(fill="x", padx=8)
        ttk.Button(tab, text="ローマ字に変換",
                   command=self._convert_romaji).pack(pady=4)
        ttk.Label(tab, text="文章 (英小文字・ピリオド・カンマ・コロン・空白。"
                            "231文字までは短いリンク、それ以上は長い形式)"
                  ).pack(anchor="w", padx=8, pady=4)
        self.text_input = tk.Text(tab, height=12, wrap="word")
        self.text_input.pack(fill="both", expand=True, padx=8)
        self.trailing = tk.BooleanVar(value=True)
        ttk.Checkbutton(tab, text="末尾に空白を足す (続きの文字を防ぐ)",
                        variable=self.trailing).pack(anchor="w", padx=8)
        row = ttk.Frame(tab)
        row.pack(pady=8)
        ttk.Button(row, text="プレビュー",
                   command=self._preview_from_text).pack(side="left", padx=4)
        ttk.Button(row, text="本リンクを作る",
                   command=self._make_from_text).pack(side="left", padx=4)

    def _image_tab(self, nb):
        tab = ttk.Frame(nb)
        nb.add(tab, text="画像から作る")
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=4)
        ttk.Button(row, text="画像を選ぶ",
                   command=self._choose_image).pack(side="left")
        self.image_label = ttk.Label(row, text="(未選択)")
        self.image_label.pack(side="left", padx=8)
        self.binary = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="モノクロ (o一色)",
                        variable=self.binary,
                        command=self._render_art).pack(side="left", padx=8)
        self.trim = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="周りの空白を切る", variable=self.trim,
                        command=self._render_art).pack(side="left", padx=8)
        self.invert = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="明暗反転", variable=self.invert,
                        command=self._render_art).pack(side="left", padx=8)
        ttk.Label(row, text="しきい値").pack(side="left", padx=(8, 0))
        self.threshold = tk.DoubleVar(value=0.75)
        ttk.Scale(row, from_=0.1, to=0.95, variable=self.threshold,
                  length=120,
                  command=lambda _v: self._render_art()).pack(side="left")
        row2 = ttk.Frame(tab)
        row2.pack(fill="x", padx=8, pady=2)
        ttk.Label(row2, text="大きさ").pack(side="left")
        self.zoom = tk.DoubleVar(value=1.0)
        ttk.Scale(row2, from_=0.2, to=2.0, variable=self.zoom, length=120,
                  command=lambda _v: self._render_art()).pack(side="left")
        ttk.Label(row2, text="左右").pack(side="left", padx=(12, 0))
        self.offset_x = tk.DoubleVar(value=0)
        ttk.Scale(row2, from_=-40, to=40, variable=self.offset_x,
                  length=120,
                  command=lambda _v: self._render_art()).pack(side="left")
        ttk.Label(row2, text="上下").pack(side="left", padx=(12, 0))
        self.offset_y = tk.DoubleVar(value=0)
        ttk.Scale(row2, from_=-10, to=10, variable=self.offset_y,
                  length=120,
                  command=lambda _v: self._render_art()).pack(side="left")
        ttk.Button(row2, text="リセット",
                   command=self._reset_image_controls).pack(
                       side="left", padx=12)
        self.art_preview = tk.Text(tab, height=18, wrap="none",
                                   font=("Consolas", 9))
        self.art_preview.pack(fill="both", expand=True, padx=8)
        ttk.Label(tab, text="絵の後ろに続ける文章 (任意、2ページ目から)"
                  ).pack(anchor="w", padx=8, pady=4)
        self.after_text = tk.Text(tab, height=4, wrap="word")
        self.after_text.pack(fill="x", padx=8)
        row = ttk.Frame(tab)
        row.pack(pady=8)
        ttk.Button(row, text="プレビュー",
                   command=self._preview_from_image).pack(side="left", padx=4)
        ttk.Button(row, text="本リンクを作る",
                   command=self._make_from_image).pack(side="left", padx=4)

    def _decode_tab(self, nb):
        tab = ttk.Frame(nb)
        nb.add(tab, text="リンクを読む")
        ttk.Label(tab, text="本リンクを貼る").pack(anchor="w", padx=8, pady=4)
        self.decode_input = tk.Text(tab, height=4, wrap="word")
        self.decode_input.pack(fill="x", padx=8)
        ttk.Button(tab, text="本文を取り出す",
                   command=self._decode).pack(pady=8)
        self.decode_output = tk.Text(tab, height=20, wrap="none",
                                     font=("Consolas", 10))
        self.decode_output.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    # --- ledger ---------------------------------------------------
    LEDGER_PATH = os.path.join(os.path.expanduser("~"),
                               ".library-link-maker-ledger.jsonl")

    def _ledger_tab(self, nb):
        tab = ttk.Frame(nb)
        nb.add(tab, text="控え帳")
        self.ledger_list = tk.Listbox(tab, height=20)
        self.ledger_list.pack(fill="both", expand=True, padx=8, pady=8)
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(row, text="コピー",
                   command=self._ledger_copy).pack(side="left")
        ttk.Button(row, text="ブラウザで開く",
                   command=self._ledger_open).pack(side="left", padx=4)
        ttk.Button(row, text="削除",
                   command=self._ledger_delete).pack(side="left", padx=4)
        ttk.Button(row, text="書き出し",
                   command=self._ledger_export).pack(side="left", padx=4)
        ttk.Button(row, text="読み込み",
                   command=self._ledger_import).pack(side="left", padx=4)
        self._ledger_refresh()

    def _ledger_entries(self):
        try:
            with open(self.LEDGER_PATH, encoding="utf-8") as f:
                return parse_ledger_lines(f)[0]
        except OSError:
            return []

    def _ledger_write(self, entries):
        with open(self.LEDGER_PATH, "w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")

    def _ledger_refresh(self):
        if not hasattr(self, "ledger_list"):
            return
        self.ledger_list.delete(0, "end")
        for e in self._ledger_entries():
            self.ledger_list.insert(
                "end", f"{e.get('at', '')}  {e.get('title', '')}  "
                       f"({len(e.get('url', ''))}文字)")

    def _ledger_selected(self):
        sel = self.ledger_list.curselection()
        entries = self._ledger_entries()
        if not sel or sel[0] >= len(entries):
            return None
        return entries[sel[0]]

    def _ledger_copy(self):
        e = self._ledger_selected()
        if e:
            self._set_url(e["url"], record=False)
            self._copy()

    def _ledger_open(self):
        e = self._ledger_selected()
        if e:
            webbrowser.open(e["url"])

    def _ledger_delete(self):
        sel = self.ledger_list.curselection()
        entries = self._ledger_entries()
        if not sel or sel[0] >= len(entries):
            return
        del entries[sel[0]]
        self._ledger_write(entries)
        self._ledger_refresh()

    def _ledger_export(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("JSON", "*.json")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._ledger_entries(), f, ensure_ascii=False,
                          indent=1)

    def _ledger_import(self):
        path = filedialog.askopenfilename(
            filetypes=[("JSON", "*.json"), ("すべて", "*.*")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                imported = json.load(f)
            if not isinstance(imported, list):
                raise ValueError("書き出しファイルの形式ではありません")
            entries, added, skipped = merge_ledger_entries(
                self._ledger_entries(), imported)
            self._ledger_write(entries)
            self._ledger_refresh()
            messagebox.showinfo(
                "読み込み",
                f"{added}件追加しました"
                + (f"（重複・不正な{skipped}件は見送り）" if skipped else ""))
        except Exception as e:
            messagebox.showerror("エラー", str(e))

    def _set_url(self, url, title="", record=True):
        self.url_text.delete("1.0", "end")
        self.url_text.insert("1.0", url)
        self.url_len.config(text=f"{len(url)}文字")
        if record:
            entry = {
                "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                "title": (title or url)[:60],
                "url": url,
            }
            try:
                with open(self.LEDGER_PATH, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except OSError:
                pass
            self._ledger_refresh()

    def _get_url(self):
        return self.url_text.get("1.0", "end").strip()

    def _copy(self):
        text = self._get_url()
        # Tk's clipboard can truncate long text on Windows; use the
        # Win32 clipboard directly there.
        if sys.platform == "win32":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                kernel32 = ctypes.windll.kernel32
                data = text.encode("utf-16-le") + b"\x00\x00"
                handle = kernel32.GlobalAlloc(0x0002, len(data))
                ptr = kernel32.GlobalLock(handle)
                ctypes.memmove(ptr, data, len(data))
                kernel32.GlobalUnlock(handle)
                user32.OpenClipboard(0)
                user32.EmptyClipboard()
                user32.SetClipboardData(13, handle)  # CF_UNICODETEXT
                user32.CloseClipboard()
                return
            except Exception:
                pass
        self.clipboard_clear()
        self.clipboard_append(text)

    def _open(self):
        url = self._get_url()
        if url:
            webbrowser.open(url)

    def _convert_romaji(self):
        text = self.jp_input.get("1.0", "end").strip()
        if not text:
            messagebox.showwarning("入力なし", "日本語を入れてください")
            return
        try:
            import romaji
            converted = romaji.to_romaji(text)
        except Exception as e:
            messagebox.showerror(
                "変換エラー",
                f"ローマ字変換に失敗しました: {e}\n"
                "cutlet / fugashi / unidic-lite が入っているか確認してください")
            return
        self.text_input.delete("1.0", "end")
        self.text_input.insert("1.0", converted)

    def _show_preview(self, text):
        """Show text laid out as book pages (80 chars x 40 lines)."""
        pages = [text[i:i + 3200] for i in range(0, len(text), 3200)] or [""]
        win = tk.Toplevel(self)
        win.title("プレビュー")
        win.geometry("860x760")
        state = {"page": 0}
        body = tk.Text(win, wrap="none", font=("Consolas", 10))
        body.pack(fill="both", expand=True, padx=8, pady=8)
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=8, pady=(0, 8))
        label = ttk.Label(bar, text="")
        label.pack(side="left", padx=8)

        def render():
            page = pages[state["page"]]
            lines = [page[i:i + 80] for i in range(0, len(page), 80)]
            body.delete("1.0", "end")
            body.insert("1.0", "\n".join(lines))
            label.config(text=f"{state['page'] + 1} / {len(pages)} ページ")

        def move(delta):
            state["page"] = min(max(0, state["page"] + delta),
                                 len(pages) - 1)
            render()

        ttk.Button(bar, text="前のページ",
                   command=lambda: move(-1)).pack(side="left")
        ttk.Button(bar, text="次のページ",
                   command=lambda: move(1)).pack(side="left", padx=4)
        render()

    def _preview_from_text(self):
        text = self.text_input.get("1.0", "end").strip("\n")
        if not text.strip():
            messagebox.showwarning("入力なし", "文章を入れてください")
            return
        self._show_preview(prepare_text(text, self.trailing.get()))

    def _preview_from_image(self):
        if not self.art_text:
            messagebox.showwarning("画像なし", "先に画像を選んでください")
            return
        self._render_art()
        after = self.after_text.get("1.0", "end").strip()
        self._show_preview(self.art_text + (after + " " if after else ""))

    def _warn_dropped(self, text):
        dropped = sorted({ch for ch in text
                          if ch not in lib.ALPHABET
                          and not ("A" <= ch <= "Z")
                          and ch not in "\n\t"})
        if dropped:
            messagebox.showwarning(
                "使えない文字",
                "図書館の文字集合にない文字は落ちます: "
                + " ".join(dropped[:20]))

    def _verify_url(self, url, expected):
        """Round-trip check: decode the link and compare the head."""
        try:
            ok = verify_roundtrip(url, expected)
            self.url_len.config(
                text=f"{len(url)}文字 / 検証{'OK' if ok else '不一致'}")
        except Exception:
            self.url_len.config(text=f"{len(url)}文字 / 検証失敗")

    def _make_from_text(self):
        text = self.text_input.get("1.0", "end").strip("\n")
        if not text.strip():
            messagebox.showwarning("入力なし", "文章を入れてください")
            return
        self._warn_dropped(text)
        try:
            url = encode_text(text, self.trailing.get())
            self._set_url(url, title=text.strip()[:60])
            self._verify_url(url, prepare_text(text, self.trailing.get()))
        except Exception as e:
            messagebox.showerror("エラー", str(e))

    def _choose_image(self):
        path = filedialog.askopenfilename(
            filetypes=[("画像", "*.png *.jpg *.jpeg *.gif *.bmp"),
                       ("すべて", "*.*")])
        if not path:
            return
        self.image_path = path
        self.image_label.config(text=path)
        self._render_art()

    def _reset_image_controls(self):
        self.zoom.set(1.0)
        self.offset_x.set(0)
        self.offset_y.set(0)
        self.threshold.set(0.75)
        self.invert.set(False)
        self._render_art()

    def _render_art(self):
        if not self.image_path:
            return
        try:
            if self.binary.get():
                from PIL import Image
                import numpy as np
                raw = Image.open(self.image_path).convert("RGBA")
                bg = Image.new("RGBA", raw.size, (255, 255, 255, 255))
                im = Image.alpha_composite(bg, raw).convert("L")
                if self.trim.get():
                    a0 = np.array(im)
                    mask = a0 < 250
                    if mask.any():
                        ys, xs = np.where(mask)
                        im = im.crop((xs.min(), ys.min(),
                                      xs.max() + 1, ys.max() + 1))
                # Fit into 80x40 dots preserving aspect (2 dots per
                # character row), then OR vertical pairs.
                scale = min(78 / im.width,
                            38 / im.height) * self.zoom.get()
                w = max(1, round(im.width * scale))
                h = max(1, round(im.height * scale))
                if w > 80 or h > 40:
                    shrink = min(80 / w, 40 / h)
                    w = max(1, int(w * shrink))
                    h = max(1, int(h * shrink))
                small = im.resize((w, h), Image.LANCZOS)
                canvas = Image.new("L", (80, 40), 255)
                ox = min(max(round(self.offset_x.get()),
                             -((80 - w) // 2)), (80 - w) // 2)
                canvas.paste(small, ((80 - w) // 2 + ox,
                                     (40 - h) // 2))
                small = canvas
                w, h = 80, 40
                arr = np.array(small, dtype=float)
                # Adaptive threshold: light-gray dots on white need a
                # high cutoff or the shape thins out and breaks.
                threshold = arr.min() + self.threshold.get() * (
                    arr.max() - arr.min())
                a = arr < threshold
                if self.invert.get():
                    a = ~a
                if h % 2:
                    a = np.vstack([a, np.zeros((1, w), dtype=bool)])
                a = a.reshape(-1, 2, w).any(axis=1)
                pad = (80 - w) // 2
                lines = [" " * pad + "".join("o" if v else " " for v in row)
                         for row in a]
                self.art_text = img.page_text(
                    lines, top_offset=round(self.offset_y.get()))
            else:
                lines = img.image_to_lines(
                    self.image_path, invert=self.invert.get(),
                    threshold=self.threshold.get(), zoom=self.zoom.get(),
                    offset_x=round(self.offset_x.get()),
                    offset_y=0, trim=self.trim.get())
                self.art_text = img.page_text(
                    lines, top_offset=round(self.offset_y.get()))
        except Exception as e:
            self.art_text = ""
            messagebox.showerror("エラー", str(e))
            return
        self.art_preview.delete("1.0", "end")
        self.art_preview.insert("1.0", "\n".join(
            self.art_text[i:i + 80].rstrip()
            for i in range(0, len(self.art_text), 80)))

    def _make_from_image(self):
        if not self.art_text:
            messagebox.showwarning("画像なし", "先に画像を選んでください")
            return
        self._render_art()
        after = self.after_text.get("1.0", "end").strip()
        if after:
            self._warn_dropped(after)
        text = self.art_text + (after + " " if after else "")
        try:
            url = lib.make_vector_book(text, payload="p")["url"]
            self._set_url(url,
                          title=os.path.basename(self.image_path or "image"))
            self._verify_url(url, text)
        except Exception as e:
            messagebox.showerror("エラー", str(e))

    def _decode(self):
        # Remove whitespace/newlines that may sneak in when copying
        # a wrapped long URL.
        url = "".join(self.decode_input.get("1.0", "end").split())
        if not url:
            return
        try:
            result = lib._decode_any(url)
            if result.get("form") == "vector":
                # Reconstruct every page the link specifies, not just
                # the first, and lay it out as 80-char rows.
                total = 42 + result["start"] + len(result["digits"])
                pages = (total + 3199) // 3200
                text = "".join(
                    lib.vector_page_text(
                        result["coords"], result["book_id"], p,
                        result["head"], result["digits"], result["start"])
                    for p in range(1, pages + 1))[:total]
            else:
                text = result.get("text") or result.get("page") \
                    or str(result)
            text = "\n".join(text[i:i + 80]
                             for i in range(0, len(text), 80))
        except Exception as e:
            messagebox.showerror("エラー", str(e))
            return
        self.decode_output.delete("1.0", "end")
        self.decode_output.insert("1.0", text)


if __name__ == "__main__":
    App().mainloop()
