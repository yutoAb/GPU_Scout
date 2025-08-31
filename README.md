## 🚀 GPU Scout 使用方法

このツールは、複数のリモートサーバに SSH 接続し、GPU の使用状況を収集・一覧表示するツールです。

### 🔧 ビルド

まずは Docker イメージをビルドします：

```bash
docker build -t gpu_scout .
```

### 🚀 実行方法

```bash
docker run --rm -it -v $HOME/.ssh:/root/.ssh gpu_scout bash
```

### 🔐 パーミッション設定（最初の 1 回のみ）

SSH 設定ファイルの権限を修正します（※ボリュームが読み取り専用でないことを確認してください）：

```bash
chmod 600 /root/.ssh/config
chmod 600 /root/.ssh/id_rsa
chmod 644 /root/.ssh/known_hosts
```

### ▶️ GPU 情報の取得

```bash
python3 gpu_scout.py --pattern g*
```

オプションで接続対象ホスト名のパターン指定が可能です（例：`g14`, `g15` などにマッチ）。

### ⏹ 終了方法

終了するには `Ctrl + D` または `exit` を実行してください。

---

### 💡 補足

- `.ssh/config` に各ホスト（例：g14, g15, ...）の設定が必要です。
- `--pattern` の代わりに `--hosts g14 g15` のように明示指定も可能です。
- 接続に失敗したホストは `[host] error rc=255` と表示されます。

---
