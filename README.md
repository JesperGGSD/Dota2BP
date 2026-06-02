# BP Knowledge Base

Dota 2 BP 数据知识库与本地分析服务。当前版本为 `0.1`，重点覆盖英雄库、战队详情、比赛复盘、英雄对抗、战队组合和第一版 BP 规则评分。

## 快速启动

只用已有本地缓存重建分析数据：

```bash
python3 sync_bp.py --offline
```

同步数据、构建分析表并启动页面：

```bash
python3 sync_bp.py --serve
```

打开：

```text
http://127.0.0.1:8766/
```

OpenDota 请求会串行执行，默认每次请求至少间隔 `1` 秒，每个接口最多重试 `2` 次。原始响应会写入 `data/raw/`，失败项会写入 `data/raw/failures.jsonl`。

## 常用参数

```bash
python3 sync_bp.py --offline
python3 sync_bp.py --serve --port 8766
python3 sync_bp.py --api-key YOUR_OPENDOTA_KEY
python3 sync_bp.py --active-team-limit 100 --match-limit-per-team 1
python3 sync_bp.py --skip-liquipedia
```

## 主要数据表

- `heroes`：英雄基础信息与头像。
- `hero_stats`：英雄职业与高分段统计。
- `teams`：战队基础信息。
- `team_players`：当前队员。
- `player_heroes`：选手英雄池。
- `player_match_heroes`：从比赛详情校准出的选手英雄池。
- `team_hero_pairs`：战队常用英雄组合。
- `hero_vs_hero`：本地比赛中的英雄对抗。
- `draft_samples`：职业比赛 BP 训练样本。
- `hero_counter_matrix`：预计算英雄克制矩阵。
- `hero_synergy_matrix`：预计算英雄协同矩阵。

## 手动命令

初始化数据库：

```bash
python3 service.py init-db
```

同步活跃战队与基础比赛：

```bash
python3 service.py sync-active --active-team-limit 100 --sync-player-heroes --sync-team-matches --match-limit-per-team 1 --sync-hero-matchups
```

重建当前阵容和 BP 分析：

```bash
python3 service.py build-current-roster-analytics
python3 service.py build-bp-matrices
```

启动页面：

```bash
python3 service.py serve --port 8766
```

## 版本 0.1 范围

- 中文英雄库，按力量、敏捷、智力、全才分组。
- 战队列表与战队详情。
- 当前阵容、比赛记录、比赛详情与复盘。
- 英雄对抗、分路组合对抗。
- BP 评分接口 `/api/draft-score`，包含 pick/ban 推荐和透明分项。

后续版本会继续强化 BP 搜索、版本过滤、选手位置模型和更稳定的胜率预测模型。
