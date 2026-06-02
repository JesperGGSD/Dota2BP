#!/usr/bin/env python3
"""Dota 2 BP 阵容胜率推理模块。"""

import json
from itertools import combinations
from pathlib import Path


ARTIFACT_DIR = Path(__file__).resolve().parent / "artifacts"
DEFAULT_CONFIG_PATH = ARTIFACT_DIR / "feature_config.json"


def calibrate_winrate(p):
    """对模型原始概率做保守校准，避免小样本模型输出过于极端。"""
    return 0.5 + (p - 0.5) * 0.35


def _mean(values, fallback):
    """计算均值；当列表为空时使用兜底值。"""
    clean = [float(value) for value in values if value is not None]
    return sum(clean) / len(clean) if clean else float(fallback)


def _hero_key(hero_id):
    """feature_config 中英雄和队伍 id 都以字符串作为 key。"""
    return str(int(hero_id))


def _pair_key(hero_a, hero_b, ordered=False):
    """协同矩阵使用排序后的组合 key；克制矩阵使用有方向的 key。"""
    if ordered:
        return f"{int(hero_a)},{int(hero_b)}"
    first, second = sorted([int(hero_a), int(hero_b)])
    return f"{first},{second}"


def _parse_patch(patch):
    """把 7.41c / 7.41 / all 等版本输入转换成模型可吃的数值特征。"""
    if patch is None:
        return 0.0
    if isinstance(patch, (int, float)):
        return float(patch)
    text = str(patch).strip().lower()
    if not text or text == "all":
        return 0.0
    number = ""
    for char in text:
        if char.isdigit() or char == ".":
            number += char
        elif number:
            break
    try:
        return float(number) if number else 0.0
    except ValueError:
        return 0.0


class DraftWinratePredictor:
    """加载 artifacts 中的 joblib 模型，并按 feature_config 构造特征做推理。"""

    def __init__(self, config_path=DEFAULT_CONFIG_PATH):
        self.config_path = Path(config_path)
        self.config = self._load_config(self.config_path)
        self.feature_columns = list(self.config["feature_columns"])
        self.model = self._load_model()

    def _load_config(self, path):
        """加载 feature_config.json。"""
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)

    def _load_model(self):
        """加载 joblib 模型；不在这里训练或改写模型。"""
        try:
            import joblib
        except ImportError as exc:
            raise RuntimeError("缺少 joblib，无法加载 BP 胜率模型。请安装 joblib/scikit-learn 后重试。") from exc
        model_file = self.config.get("model_file") or "draft_winrate_model.joblib"
        model_path = self.config_path.parent / model_file
        return joblib.load(model_path)

    def predict(self, radiant_heroes, dire_heroes, radiant_team_id=None, dire_team_id=None, patch=None):
        """输入双方英雄、战队和版本，返回校准后的天辉/夜魇胜率。"""
        features = self.build_features(radiant_heroes, dire_heroes, radiant_team_id, dire_team_id, patch)
        feature_vector = [[features[column] for column in self.feature_columns]]
        raw_radiant_winrate = self._predict_radiant_probability(feature_vector)
        calibrated = calibrate_winrate(raw_radiant_winrate)
        confidence_label = self._confidence_label(calibrated, radiant_heroes, dire_heroes)
        return {
            "radiant_winrate": round(calibrated * 100, 2),
            "dire_winrate": round((1 - calibrated) * 100, 2),
            "confidence_label": confidence_label,
            "raw_radiant_winrate": round(raw_radiant_winrate * 100, 2),
            "features": features,
            "feature_columns": self.feature_columns,
        }

    def build_features(self, radiant_heroes, dire_heroes, radiant_team_id=None, dire_team_id=None, patch=None):
        """严格按 feature_config.json 的 feature_columns 构造特征。"""
        radiant_heroes = [int(hero_id) for hero_id in radiant_heroes]
        dire_heroes = [int(hero_id) for hero_id in dire_heroes]

        radiant = self._side_features(radiant_heroes, radiant_team_id)
        dire = self._side_features(dire_heroes, dire_team_id)
        radiant_counter = self._counter_average(radiant_heroes, dire_heroes)
        dire_counter = self._counter_average(dire_heroes, radiant_heroes)

        values = {
            "radiant_avg_hero_winrate": radiant["avg_hero_winrate"],
            "dire_avg_hero_winrate": dire["avg_hero_winrate"],
            "hero_winrate_diff": radiant["avg_hero_winrate"] - dire["avg_hero_winrate"],
            "radiant_fast_winrate": radiant["fast_winrate"],
            "dire_fast_winrate": dire["fast_winrate"],
            "fast_winrate_diff": radiant["fast_winrate"] - dire["fast_winrate"],
            "radiant_mid_winrate": radiant["mid_winrate"],
            "dire_mid_winrate": dire["mid_winrate"],
            "mid_winrate_diff": radiant["mid_winrate"] - dire["mid_winrate"],
            "radiant_late_winrate": radiant["late_winrate"],
            "dire_late_winrate": dire["late_winrate"],
            "late_winrate_diff": radiant["late_winrate"] - dire["late_winrate"],
            "radiant_fast_share": radiant["fast_share"],
            "dire_fast_share": dire["fast_share"],
            "fast_share_diff": radiant["fast_share"] - dire["fast_share"],
            "radiant_mid_share": radiant["mid_share"],
            "dire_mid_share": dire["mid_share"],
            "mid_share_diff": radiant["mid_share"] - dire["mid_share"],
            "radiant_late_share": radiant["late_share"],
            "dire_late_share": dire["late_share"],
            "late_share_diff": radiant["late_share"] - dire["late_share"],
            "radiant_tempo_score": radiant["tempo_score"],
            "dire_tempo_score": dire["tempo_score"],
            "tempo_diff": radiant["tempo_score"] - dire["tempo_score"],
            "radiant_scaling_score": radiant["scaling_score"],
            "dire_scaling_score": dire["scaling_score"],
            "scaling_diff": radiant["scaling_score"] - dire["scaling_score"],
            "radiant_synergy_avg": radiant["synergy_avg"],
            "dire_synergy_avg": dire["synergy_avg"],
            "synergy_diff": radiant["synergy_avg"] - dire["synergy_avg"],
            "radiant_counter_avg": radiant_counter,
            "dire_counter_avg": dire_counter,
            "counter_diff": radiant_counter - dire_counter,
            "radiant_team_hero_pick_comfort": radiant["team_hero_pick_comfort"],
            "dire_team_hero_pick_comfort": dire["team_hero_pick_comfort"],
            "team_hero_pick_comfort_diff": radiant["team_hero_pick_comfort"] - dire["team_hero_pick_comfort"],
            "radiant_team_hero_winrate_comfort": radiant["team_hero_winrate_comfort"],
            "dire_team_hero_winrate_comfort": dire["team_hero_winrate_comfort"],
            "team_hero_winrate_comfort_diff": radiant["team_hero_winrate_comfort"] - dire["team_hero_winrate_comfort"],
            "patch": _parse_patch(patch),
        }
        return {column: float(values.get(column, 0.0)) for column in self.feature_columns}

    def _side_features(self, hero_ids, team_id):
        """构造单方阵容特征，缺失英雄或队伍数据时使用全局兜底。"""
        hero_stats = self.config.get("hero_stats", {})
        global_winrate = float(hero_stats.get("global_winrate", 0.5))
        hero_winrate = hero_stats.get("hero_winrate", {})
        bucket_winrate = hero_stats.get("hero_bucket_winrate", {})
        bucket_share = hero_stats.get("hero_bucket_share", {})

        avg_hero_winrate = _mean([hero_winrate.get(_hero_key(hero_id), global_winrate) for hero_id in hero_ids], global_winrate)
        fast_winrate = _mean([bucket_winrate.get(_hero_key(hero_id), {}).get("fast", global_winrate) for hero_id in hero_ids], global_winrate)
        mid_winrate = _mean([bucket_winrate.get(_hero_key(hero_id), {}).get("mid", global_winrate) for hero_id in hero_ids], global_winrate)
        late_winrate = _mean([bucket_winrate.get(_hero_key(hero_id), {}).get("late", global_winrate) for hero_id in hero_ids], global_winrate)
        fast_share = _mean([bucket_share.get(_hero_key(hero_id), {}).get("fast", 1 / 3) for hero_id in hero_ids], 1 / 3)
        mid_share = _mean([bucket_share.get(_hero_key(hero_id), {}).get("mid", 1 / 3) for hero_id in hero_ids], 1 / 3)
        late_share = _mean([bucket_share.get(_hero_key(hero_id), {}).get("late", 1 / 3) for hero_id in hero_ids], 1 / 3)

        return {
            "avg_hero_winrate": avg_hero_winrate,
            "fast_winrate": fast_winrate,
            "mid_winrate": mid_winrate,
            "late_winrate": late_winrate,
            "fast_share": fast_share,
            "mid_share": mid_share,
            "late_share": late_share,
            "tempo_score": fast_share * fast_winrate + mid_share * mid_winrate,
            "scaling_score": late_share * late_winrate,
            "synergy_avg": self._synergy_average(hero_ids),
            **self._team_comfort(hero_ids, team_id),
        }

    def _synergy_average(self, hero_ids):
        """计算同队英雄两两协同均值；缺失组合按 0 处理。"""
        synergy = self.config.get("synergy", {})
        values = [float(synergy.get(_pair_key(hero_a, hero_b), 0.0)) for hero_a, hero_b in combinations(hero_ids, 2)]
        return _mean(values, 0.0)

    def _counter_average(self, own_heroes, enemy_heroes):
        """计算己方英雄对敌方英雄的有向克制均值；缺失对位按 0 处理。"""
        counter = self.config.get("counter", {})
        values = [
            float(counter.get(_pair_key(hero_id, opponent_id, ordered=True), 0.0))
            for hero_id in own_heroes
            for opponent_id in enemy_heroes
        ]
        return _mean(values, 0.0)

    def _team_comfort(self, hero_ids, team_id):
        """计算队伍英雄池熟练度，缺失 team_id 或英雄记录时走全局兜底。"""
        team_stats = self.config.get("team_stats", {})
        global_team_winrate = float(team_stats.get("global_team_winrate", 0.5))
        if team_id is None:
            return {
                "team_hero_pick_comfort": global_team_winrate,
                "team_hero_winrate_comfort": global_team_winrate,
            }

        team_key = str(int(team_id))
        team_winrate = team_stats.get("team_winrate", {}).get(team_key, global_team_winrate)
        team_games = team_stats.get("team_hero_games", {}).get(team_key, {})
        team_hero_winrate = team_stats.get("team_hero_winrate", {}).get(team_key, {})
        max_games = max(float(team_stats.get("max_team_hero_games", 1) or 1), 1.0)
        pick_values = [float(team_games.get(_hero_key(hero_id), 0)) / max_games for hero_id in hero_ids]
        winrate_values = [float(team_hero_winrate.get(_hero_key(hero_id), team_winrate)) for hero_id in hero_ids]
        return {
            "team_hero_pick_comfort": _mean(pick_values, global_team_winrate),
            "team_hero_winrate_comfort": _mean(winrate_values, global_team_winrate),
        }

    def _predict_radiant_probability(self, feature_vector):
        """用模型 predict_proba 输出 Radiant 原始胜率。"""
        # 如果模型训练时使用了 DataFrame 特征名，这里也按同样列名传入，避免列顺序或警告问题。
        try:
            import pandas as pd
            model_input = pd.DataFrame(feature_vector, columns=self.feature_columns)
        except ImportError:
            model_input = feature_vector
        probabilities = self.model.predict_proba(model_input)[0]
        classes = list(getattr(self.model, "classes_", [0, 1]))
        if 1 in classes:
            return float(probabilities[classes.index(1)])
        return float(probabilities[-1])

    def _confidence_label(self, calibrated_probability, radiant_heroes, dire_heroes):
        """根据阵容完整度和校准概率偏离程度给一个粗粒度置信标签。"""
        hero_count = len(radiant_heroes) + len(dire_heroes)
        edge = abs(calibrated_probability - 0.5)
        if hero_count < 6:
            return "低"
        if hero_count < 10 or edge < 0.04:
            return "中"
        return "高"
