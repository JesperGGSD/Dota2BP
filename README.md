# BP Knowledge Base

Dota 2 BP 数据知识库与本地分析服务。当前版本为 `0.2.0`，重点覆盖英雄库、战队详情、比赛复盘、英雄对抗、BP 模拟、职业比赛样本同步和阵容胜率推理。

## 快速启动

只用已有本地缓存重建分析数据：

```bash
python3 sync_bp.py --offline
```

同步数据、构建分析表并启动页面：

```bash
python3 sync_bp.py --serve
```

拉取更大的职业比赛样本并重建 BP 分析表：

```bash
python3 fetch_pro_matches.py --target 2000
```

该脚本会优先用 OpenDota Explorer 获取职业 Captain's Mode 比赛 ID，并逐场缓存 `/matches/{match_id}`。默认请求间隔 `1` 秒，最多重试 `2` 次。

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

首次使用 Joblib 胜率模型前，需要本地安装推理依赖：

```bash
python3 -m pip install joblib scikit-learn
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
- `team_hero_pool`：按战队聚合的英雄池、近期使用与胜率。

## 模型文件

- `artifacts/draft_winrate_model.joblib`：阵容胜率推理模型，只用于预测，不在本项目启动流程中重新训练。
- `artifacts/feature_config.json`：特征列顺序、英雄统计、队伍统计、协同矩阵和克制矩阵配置。
- `artifacts/model_metadata.json`：模型训练样本量和基础指标记录。

`/api/draft-winrate` 会按 `feature_config.json` 中的 `feature_columns` 顺序构造特征，调用模型 `predict_proba` 输出 Radiant 原始胜率，并使用：

```text
0.5 + (p - 0.5) * 0.35
```

进行保守校准。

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

## 版本 0.2.0 范围

- 中文英雄库，按力量、敏捷、智力、全才分组。
- 战队列表与战队详情。
- 当前阵容、比赛记录、比赛详情与复盘。
- 英雄对抗、分路组合对抗。
- BP 模拟页，支持先手/后手、己方/对手战队、按当前职业赛 Captain's Mode 24 手顺序推进。
- 英雄选择弹窗按力量、敏捷、智力、全才横向分列，每列英雄纵向滚动。
- 已选/已禁英雄自动锁定，电脑方使用内部规则评分模型自动 BP，不在页面展示推荐过程。
- 模拟 BP 历史记录，完成一局后写入浏览器本地缓存。
- Joblib 阵容胜率推理接口 `/api/draft-winrate`，返回天辉/夜魇校准胜率和置信度。
- `fetch_pro_matches.py` 支持拉取更大的职业比赛样本，默认限速 1 秒、最多重试 2 次。

## 后续计划

- 继续补充更多职业比赛数据，提高阵容、协同、克制样本覆盖。
- 优化阵容胜率算法，逐步完善版本、战队、选手、对位和时间窗口权重。
- 调整电脑 BP 智能选择，让自动 Ban/Pick 更像真实职业 BP 决策。
- 继续完善 BP 历史复盘、版本下钻和模型解释能力。
