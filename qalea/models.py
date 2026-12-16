"""Small CPU-first predictors. Features always precede the target in the same batch."""

import numpy as np
from threadpoolctl import threadpool_limits

WINDOW = 16
SEED = 7391
BASIC = ("majority", "repeat", "logistic", "mlp")
FULL = BASIC + ("xgboost", "lstm", "transformer", "autoencoder")


def windows(batches):
    from .core import SHOTS

    if not batches:
        raise ValueError("empty split")
    chunks = []
    for bits in batches:
        if len(bits) != SHOTS or set(bits) - set("01"):
            raise ValueError("invalid raw batch")
        arr = np.frombuffer(bits.encode("ascii"), dtype=np.uint8) - 48
        chunks.append(np.lib.stride_tricks.sliding_window_view(arr, WINDOW + 1))
    a = np.concatenate(chunks)
    return a[:, :-1].astype("float32"), a[:, -1].astype("int64")


def deep(name, x, y, z, device):
    import torch
    from torch import nn

    torch.set_num_threads(1)
    torch.manual_seed(SEED)

    class Sequence(nn.Module):
        def __init__(self):
            super().__init__()
            if name == "lstm":
                self.net = nn.LSTM(1, 12, batch_first=True)
                self.head = nn.Linear(12, 1)
            else:
                self.emb = nn.Linear(1, 12)
                self.pos = nn.Parameter(torch.randn(1, WINDOW, 12) * 0.1)
                self.net = nn.TransformerEncoderLayer(
                    12, 2, 24, dropout=0.0, batch_first=True
                )
                self.head = nn.Linear(12, 1)

        def forward(self, v):
            v = v.unsqueeze(-1)
            h = self.net(v)[0] if name == "lstm" else self.net(self.emb(v) + self.pos)
            return self.head(h[:, -1]).squeeze(1)

    if name == "autoencoder":
        net = nn.Sequential(nn.Linear(WINDOW, 5), nn.Tanh(), nn.Linear(5, WINDOW))
    else:
        net = Sequence()
    net = net.to(device)
    opt = torch.optim.Adam(net.parameters(), lr=0.008)
    inputs = torch.from_numpy(x).to(device)
    labels = inputs if name == "autoencoder" else torch.from_numpy(y).float().to(device)
    loss = nn.BCEWithLogitsLoss()
    for _ in range(3):
        for idx in torch.randperm(len(x), device=device).split(256):
            opt.zero_grad()
            loss(net(inputs[idx]), labels[idx]).backward()
            opt.step()
    net.eval()
    with torch.no_grad():

        def infer(v):
            return torch.cat([net(chunk).sigmoid() for chunk in v.split(512)])

        test = torch.from_numpy(z).to(device)
        if name == "autoencoder":
            return {
                label: float(((infer(v) - v) ** 2).mean().item())
                for label, v in [("train_mse", inputs), ("test_mse", test)]
            }
        return infer(test).cpu().numpy()


def fit_one(name, train, test, device="cpu"):
    from scipy.stats import binomtest

    if name not in FULL:
        raise ValueError("unknown model")
    x, y = windows(train)
    z, t = windows(test)
    with threadpool_limits(limits=1):
        if name == "majority":
            prob = np.full(len(t), y.mean())
        elif name == "repeat":
            prob = z[:, -1]
        elif name in ("logistic", "mlp", "xgboost"):
            if len(np.unique(y)) != 2:
                raise ValueError("constant training labels")
            if name == "logistic":
                from sklearn.linear_model import LogisticRegression

                model = LogisticRegression(random_state=SEED)
            elif name == "mlp":
                from sklearn.neural_network import MLPClassifier

                model = MLPClassifier(
                    hidden_layer_sizes=(16,),
                    early_stopping=True,
                    random_state=SEED,
                    max_iter=60,
                )
            else:
                from xgboost import XGBClassifier

                model = XGBClassifier(
                    n_jobs=1, max_depth=3, n_estimators=32, random_state=SEED
                )
            prob = model.fit(x, y).predict_proba(z)[:, 1]
        else:
            prob = deep(name, x, y, z, device)
            if name == "autoencoder":
                return dict(model=name, task="reconstruction", **prob)
    if not np.isfinite(prob).all():
        raise ValueError("nonfinite prediction")
    hits = int(((prob >= 0.5) == t).sum())
    return dict(
        model=name,
        task="next_bit",
        n=len(t),
        hits=hits,
        accuracy=hits / len(t),
        brier=float(np.mean((t - prob) ** 2)),
        p_iid_fair=float(binomtest(hits, len(t), 0.5).pvalue),
    )
