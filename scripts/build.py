#!/usr/bin/env python3
"""scrpts/build.py - 小説原稿の自動見出し補正＆ビルドスクリプト.

機能:
1. `src/title.md` を先頭として読み込み（表紙・作品タイトルのため見出しシフトはスキップ）。
2. `src/` 配下のその他の Markdown ファイル（00_prologue.md, 01_episode.md, ...）を辞書順で読み込み。
3. コードブロック（```）や YAML Frontmatter を保護しつつ、
   各エピソードのトップ見出しをレベル2（##）に自動補正（配下の見出しも相対シフト）。
4. 全エピソードを連結し、`latest/novel.md` を生成。
5. `src/images/` の挿絵・表紙画像を `latest/images/` へ同期・コピー。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

# プロジェクト設定
DEFAULT_SRC_DIR = Path("src")
DEFAULT_LATEST_DIR = Path("latest")
COMBINED_FILENAME = "novel.md"
BOOK_ORDER_FILENAME = "book_order.json"

# 見出し判定用正規表現（# の後に半角または全角スペース、または行末）
HEADING_PATTERN = re.compile(r"^(#{1,6})([\s\u3000].*)?$")


def extract_frontmatter(content: str) -> tuple[str, str]:
    """YAML Frontmatter と本文を分離する."""
    if content.startswith("---\n"):
        parts = content.split("---\n", 2)
        if len(parts) >= 3:
            # parts[0] is empty, parts[1] is frontmatter, parts[2] is body
            return f"---\n{parts[1]}---\n", parts[2]
    return "", content


def find_minimum_heading_level(body: str) -> int | None:
    """本文中（コードブロック外）に存在する最小の見出しレベルを取得する."""
    in_code_block = False
    min_level: int | None = None

    for line in body.splitlines():
        trimmed = line.strip()
        if trimmed.startswith("```") or trimmed.startswith("~~~"):
            in_code_block = not in_code_block
            continue

        if not in_code_block:
            match = HEADING_PATTERN.match(line)
            if match:
                level = len(match.group(1))
                if min_level is None or level < min_level:
                    min_level = level

    return min_level


def normalize_headings(
    body: str, target_top_level: int = 2
) -> tuple[str, int, int]:
    """見出しレベルを target_top_level に揃えるよう相対シフトする.

    Returns:
        (正規化後の本文, 元の最小レベル, シフト量)
    """
    min_level = find_minimum_heading_level(body)

    # 見出しが一つも存在しない場合
    if min_level is None:
        return body, 0, 0

    shift = target_top_level - min_level
    if shift == 0:
        return body, min_level, 0

    in_code_block = False
    normalized_lines: list[str] = []

    for line in body.splitlines():
        trimmed = line.strip()
        if trimmed.startswith("```") or trimmed.startswith("~~~"):
            in_code_block = not in_code_block
            normalized_lines.append(line)
            continue

        if not in_code_block:
            match = HEADING_PATTERN.match(line)
            if match:
                current_level = len(match.group(1))
                # 1〜6の範囲にクリップ
                new_level = max(1, min(6, current_level + shift))
                rest = match.group(2) if match.group(2) is not None else ""
                normalized_lines.append(f"{'#' * new_level}{rest}")
                continue

        normalized_lines.append(line)

    return "\n".join(normalized_lines), min_level, shift


def resolve_episode_files(src_dir: Path) -> tuple[list[Path], list[str]]:
    """`book_order.json` に基づいて収録順のエピソードファイル一覧を返す.

    `book_order.json` に未記載の `.md` ファイル（`title.md` 除く）が存在する場合は、
    エピローグ（`99_epilogue.md`）の直前（なければ末尾）に辞書順で挿入する。
    """
    all_md_map = {
        f.name: f for f in src_dir.glob("*.md") if f.name != "title.md"
    }
    order_path = src_dir / BOOK_ORDER_FILENAME
    if not order_path.exists():
        return [all_md_map[name] for name in sorted(all_md_map)], []

    try:
        order_data = json.loads(order_path.read_text(encoding="utf-8"))
        configured = order_data.get("episodes", []) if isinstance(order_data, dict) else []
    except Exception as exc:
        print(
            f"[WARN] '{order_path}' の読み込みに失敗しました ({exc})。辞書順で処理します。",
            file=sys.stderr,
        )
        return [all_md_map[name] for name in sorted(all_md_map)], []

    ordered_names: list[str] = []
    seen: set[str] = set()
    for name in configured:
        if not isinstance(name, str) or name == "title.md" or name in seen:
            continue
        if name in all_md_map:
            ordered_names.append(name)
            seen.add(name)
        else:
            print(
                f"[WARN] '{order_path}' に記載の '{name}' が '{src_dir}' に見つかりません。",
                file=sys.stderr,
            )

    unlisted = sorted(name for name in all_md_map if name not in seen)
    if unlisted:
        if "99_epilogue.md" in ordered_names:
            ep_idx = ordered_names.index("99_epilogue.md")
            ordered_names[ep_idx:ep_idx] = unlisted
        else:
            ordered_names.extend(unlisted)

    return [all_md_map[name] for name in ordered_names], unlisted


def build(
    src_dir: Path,
    latest_dir: Path,
    output_filename: str = COMBINED_FILENAME,
) -> int:
    """ビルドパイプライン本体."""
    if not src_dir.exists():
        print(f"[ERROR] ソースディレクトリ '{src_dir}' が見つかりません。", file=sys.stderr)
        return 1

    latest_dir.mkdir(parents=True, exist_ok=True)

    combined_sections: list[str] = []

    print(f"=== ビルド開始: {src_dir} -> {latest_dir} ===")

    # 1. title.md を先頭に配置（見出し正規化は行わず、そのまま結合）
    title_path = src_dir / "title.md"
    if title_path.exists():
        raw_title = title_path.read_text(encoding="utf-8")
        _, title_body = extract_frontmatter(raw_title)
        if title_body.strip():
            combined_sections.append(title_body.strip())
            print(f"  - {title_path.name:<20} [先頭: タイトル・表紙]")
    else:
        print(f"[WARN] '{title_path}' が見つかりません。タイトルなしで処理を続行します。", file=sys.stderr)

    # 2. title.md 以外の各エピソードファイルを book_order.json 順（未定義時は辞書順）で収集・処理
    episode_files, unlisted_names = resolve_episode_files(src_dir)
    for name in unlisted_names:
        print(
            f"[WARN] '{name}' は {BOOK_ORDER_FILENAME} に未登録のため自動配置されました。",
            file=sys.stderr,
        )
    if not episode_files and not combined_sections:
        print(f"[WARN] '{src_dir}' 内に Markdown ファイル（*.md）がありません。", file=sys.stderr)
        return 0

    for file_path in episode_files:
        raw_content = file_path.read_text(encoding="utf-8")
        frontmatter, body = extract_frontmatter(raw_content)

        # 見出し正規化（トップレベルを ## に設定）
        normalized_body, orig_min, shift = normalize_headings(body, target_top_level=2)

        # 変換ログ
        shift_repr = f"+{shift}" if shift > 0 else str(shift)
        orig_repr = f"H{orig_min}" if orig_min is not None and orig_min > 0 else "なし"
        print(
            f"  - {file_path.name:<20} "
            f"[元トップ: {orig_repr} -> H2 (シフト: {shift_repr})]"
        )

        if normalized_body.strip():
            combined_sections.append(normalized_body.strip())

    # 3. 全編統合ファイル (novel.md) の書き出し（空行2つで連結）
    combined_file = latest_dir / output_filename
    combined_content = "\n\n".join(combined_sections) + "\n"
    combined_file.write_text(combined_content, encoding="utf-8")

    # 4. 画像ディレクトリ (images/) のコピー
    src_images = src_dir / "images"
    copied_images_count = 0
    if src_images.exists() and src_images.is_dir():
        dst_images = latest_dir / "images"
        dst_images.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            src_images,
            dst_images,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".DS_Store"),
        )
        copied_images_count = len([f for f in dst_images.iterdir() if f.is_file()])
        print(f"\n[ASSETS] 画像リソースの同期:")
        print(f"  - {src_images} -> {dst_images} ({copied_images_count} ファイル)")
    else:
        print(f"\n[WARN] 画像ディレクトリ '{src_images}' が見つかりません。画像コピーをスキップします。", file=sys.stderr)

    print(f"\n[SUCCESS] ビルド完了:")
    print(f"  - 統合ファイル: {combined_file} ({len(combined_sections)} セクション)")
    if copied_images_count > 0:
        print(f"  - 画像アセット: {latest_dir / 'images'} ({copied_images_count} ファイル)")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="小説原稿の自動見出し補正＆ビルド")
    parser.add_argument(
        "--src",
        type=Path,
        default=DEFAULT_SRC_DIR,
        help=f"ソース原稿ディレクトリ (default: {DEFAULT_SRC_DIR})",
    )
    parser.add_argument(
        "--latest",
        type=Path,
        default=DEFAULT_LATEST_DIR,
        help=f"出力先ディレクトリ (default: {DEFAULT_LATEST_DIR})",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=COMBINED_FILENAME,
        help=f"結合後ファイル名 (default: '{COMBINED_FILENAME}')",
    )
    args = parser.parse_args()

    sys.exit(build(args.src, args.latest, args.output))


if __name__ == "__main__":
    main()
