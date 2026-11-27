from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from .core import DAYS, RULES
from .steps import StrategyBuilder


class CSCV:
    def __init__(self, blocks: int = 16):
        self.S = blocks

    def run(self, R: pd.DataFrame) -> dict:
        X = R.dropna(how="all").fillna(0.0).to_numpy()
        n_obs, N = X.shape
        edges = np.linspace(0, n_obs, self.S + 1).astype(int)
        cnt = np.diff(edges).astype(float)
        s1 = np.array([X[a:b].sum(0) for a, b in zip(edges[:-1], edges[1:])])
        s2 = np.array([(X[a:b] ** 2).sum(0) for a, b in zip(edges[:-1], edges[1:])])
        full = set(range(self.S))
        logits, is_best, oos_best = [], [], []
        for comb in itertools.combinations(range(self.S), self.S // 2):
            i, o = list(comb), list(full - set(comb))
            sr_is, sr_oos = self._sharpe(s1[i], s2[i], cnt[i]), self._sharpe(s1[o], s2[o], cnt[o])
            n = int(np.nanargmax(sr_is))
            w = (np.sum(sr_oos < sr_oos[n]) + 1) / (N + 1)
            logits.append(np.log(w / (1 - w)))
            is_best.append(sr_is[n])
            oos_best.append(sr_oos[n])
        logits, is_best, oos_best = map(np.array, (logits, is_best, oos_best))
        slope = np.polyfit(is_best, oos_best, 1)[0] if np.std(is_best) > 0 else np.nan
        return {"pbo": float(np.mean(logits <= 0)), "median_logit": float(np.median(logits)),
                "prob_oos_loss": float(np.mean(oos_best < 0)), "degradation_slope": float(slope),
                "mean_is_sharpe_of_winner": float(is_best.mean()), "mean_oos_sharpe_of_winner": float(oos_best.mean()),
                "splits": len(logits), "variants": N, "blocks": self.S}

    @staticmethod
    def _sharpe(s1: np.ndarray, s2: np.ndarray, cnt: np.ndarray) -> np.ndarray:
        n = cnt.sum()
        mean = s1.sum(0) / n
        var = s2.sum(0) / n - mean ** 2
        return mean / np.sqrt(np.where(var > 0, var, np.nan)) * np.sqrt(DAYS)


class VariantGrid:
    RULE_SETS = [RULES[i:] for i in range(len(RULES))]
    BUFFERS = [0.0, 0.1, 0.2]

    def __init__(self, builder: StrategyBuilder):
        self.b = builder

    def returns(self) -> pd.DataFrame:
        b, out = self.b, {}
        for rules in self.RULE_SETS:
            b.allowed_rules = set(rules)
            t, _, _ = b.strategy9_targets()
            for F in self.BUFFERS:
                comp = b.ledger.pnl(b.hold(t.target, t.base, buffer=F > 0, F=F))
                out[f"EWMAC{rules[0]}-64_buffer{F}"] = (comp["price"] + comp["funding"] + comp["cost"]).sum(axis=1) / b.capital
        b.allowed_rules = None
        R = pd.DataFrame(out)
        return R[(R != 0).any(axis=1).cummax()]
