#!/usr/bin/env python3
"""
観察者の記録 - Audiobook Studio 起動ランナー
実行方法:
    python run_studio.py [ポート番号]
"""
import sys
import os

# プロジェクトルートを sys.path に追加
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from tools.audiobook_studio.server import run

if __name__ == "__main__":
    port = 8000
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            pass
    run(port=port)
