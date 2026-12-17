---
name: decide
description: ステージ移行・ピボット・撤退・巻き戻しなどの意思決定を記録する（DEC-NNN）。ユーザーが「次のステージに進みたい」「ピボットしたい」「この方針で続ける」「撤退」「巻き戻したい」「decide」「意思決定を記録」と言ったときに使う。
---

# /decide — ステージ移行・ピボット・巻き戻しの意思決定

重要な岐路の判断を、確信度スナップショットと巻き戻しポイント付きで記録する。

> **共通規約**（プロジェクト解決・ID/接頭辞・リンク記法と `../` 深さ・.gitkeep・承認規律）は [CLAUDE.md「スキル共通規約」](../../../CLAUDE.md) が正典。以下は本スキル固有の手順。

## 手順

1. **達成度をチェックする** — `wiki/stage.md` の移行基準の上書き（あれば優先）、なければ `playbooks/<stage>.md` の移行基準に照らし、現ステージの重点仮説の確信度・ステータスが基準を満たすか確認する。仮説の値は `python3 tools/query.py next` の表で確かめる。本文で playbook を引くときは wikilink ではなく**相対mdリンク**で書く（例 `[playbooks/psf.md](../../../../playbooks/psf.md)`。playbook は vault内ノートでないため wikilink は解決しない）。

2. **意思決定タイプを決める** — `stage-transition`（次ステージへ）/ `pivot`（仮説の方向転換）/ `persevere`（現方針を継続）/ `rollback`（過去の判断を巻き戻す）/ `kill`（撤退）のいずれか。

3. **DEC レコードを作る（ツール）** — `python3 tools/new_record.py DEC --title "<要約>" --type <タイプ> --based-on <PREFIX>-ACT-NNN[,…]` を実行する。採番・`based-on` と本文の根拠 wikilink・**確信度スナップショット表**（判断時点の全仮説の確信度・ステータス・重要度を機械転記）・`.gitkeep` 削除・index の「意思決定」表はツールが行う。根拠 ACT が無い判断はツールが受け付けない（意思決定は必ず活動に紐づける）。

4. **判断の中身を書く** — 作成されたファイルに書く:
   - **選択肢と判断理由**: 取りうる選択肢を並べ、根拠となる活動 `[[<PREFIX>-ACT-NNN]]` を挙げて選択理由を書く。影響を受ける仮説も `[[<PREFIX>-H-NNN]]` で書く。
   - **巻き戻しポイント**（誤りのシグナルと戻り先の仮説状態・問い）と **`## 次の一手`**（前を向いて次に何を検証・実行するか＝戦略的現在地。board の「現在地」に最新DECのここが射影される）を必ず明記する。

   - **pivot / rollback で新しい仮説を派生させる場合** — `python3 tools/new_record.py H … --derived-from <巻き戻し元・派生元の ID>` で起票する（派生の系譜が切れると list/relations の派生グラフに辺が出ない）。

5. **stage-transition なら stage.md を更新する** — `current-stage` と `updated` を書き換え、ステージ履歴テーブルに1行追加（意思決定列に <PREFIX>-DEC-NNN）。

6. **rollback の手順** — `rollback` のときは、戻り先の過去 DEC の「巻き戻しポイント」を読み、そこに記された仮説状態・問いへ復元する手順を提示する。復元により確信度・ステータスを戻す場合は、ユーザーの承認後に `python3 tools/apply_update.py --source <PREFIX>-DEC-NNN --summary "<要約>" --update <ID> <確信度> <ステータス> "〈…〉根拠"` で反映する（この DEC に紐づいた履歴行・log・index が一度に入る）。

7. **log を記録する** — `python3 tools/append_log.py decision <PREFIX>-DEC-NNN "<要約>" "<影響仮説・ステージ変化>"`。index の「意思決定」表は全 DEC タイプについてツールが自動で載せる（persevere/pivot/kill/rollback も孤立させない）。

## 守ること

- 意思決定は必ず根拠 ACT に紐づける。感覚だけで stage を進めない。
- 巻き戻しポイントは必ず書く。「この判断が誤りならどこに戻るか」を残すことが歴史性の核心。
- `persevere` も立派な意思決定。記録する価値がある（なぜ続けると決めたか）。
