from io import BytesIO

import numpy as np
import torch
from torch import nn

from ml_engine.evaluation import clocked_scores, metrics
from ml_engine.specs import TrainingError


class LSTMAutoencoder(nn.Module):
    def __init__(self, features, hidden):
        super().__init__()
        self.encoder = nn.LSTM(features, hidden, batch_first=True)
        self.decoder = nn.LSTM(hidden, hidden, batch_first=True)
        self.output = nn.Linear(hidden, features)

    def forward(self, inputs):
        _, (hidden, _) = self.encoder(inputs)
        latent = hidden[-1].unsqueeze(1).expand(-1, inputs.shape[1], -1).contiguous()
        decoded, _ = self.decoder(latent)
        return self.output(decoded)


def _scaled(windows, fit):
    return torch.as_tensor((windows - np.asarray(fit["mean"])) / np.asarray(fit["scale"]), dtype=torch.float32)


def errors(model, windows, fit):
    outcomes = []
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(windows), 128):
            batch = _scaled(windows[start:start + 128], fit)
            outcomes.append((model(batch) - batch).square().mean(dim=1).cpu().numpy())
    return np.concatenate(outcomes, axis=0)


def configure_torch():
    if torch.get_num_threads() != 1:
        torch.set_num_threads(1)


def train(schema, data, config, progress):
    configure_torch()
    train_set, validation, test = data
    normal_train = train_set.windows[train_set.labels == 1]
    normal_validation = validation.windows[validation.labels == 1]
    if min(len(normal_train), len(normal_validation), int((test.labels == 1).sum())) < 12:
        raise TrainingError("LSTM fitting and threshold validation need at least 12 reviewed normal windows in each split.")
    values = normal_train.reshape(-1, normal_train.shape[-1])
    scales = values.std(axis=0)
    fit = {
        "mean": values.mean(axis=0).tolist(), "scale": np.where(scales > 1e-8, scales, 1.).tolist(),
        "hidden": config["hidden"], "features": len(schema["metrics"]),
    }
    torch.manual_seed(81)
    generator = torch.Generator().manual_seed(81)
    model = LSTMAutoencoder(fit["features"], fit["hidden"])
    optimizer = torch.optim.Adam(model.parameters(), lr=.004)
    tensors = _scaled(normal_train, fit)
    for epoch in range(config["epochs"]):
        model.train()
        total = 0.
        for indexes in torch.randperm(len(tensors), generator=generator).split(64):
            batch = tensors[indexes]
            optimizer.zero_grad()
            loss = (model(batch) - batch).square().mean()
            if not torch.isfinite(loss):
                raise TrainingError("The autoencoder did not converge to a finite loss.")
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), max_norm=5)
            optimizer.step()
            total += float(loss.detach()) * len(batch)
        progress(26 + round(45 * (epoch + 1) / config["epochs"]), f"Epoch {epoch + 1} / {config['epochs']}", loss=total / len(tensors))
    progress(76, "Evaluating reconstruction on held-out sessions")
    normal_error = errors(model, normal_validation, fit).mean(axis=1)
    fit["threshold"] = max(1e-8, float(np.quantile(normal_error, .95)))
    validation_error = errors(model, validation.windows, fit).mean(axis=1)
    test_error = errors(model, test.windows, fit).mean(axis=1)
    _, timing = clocked_scores(lambda window: errors(model, window, fit).mean(axis=1), test.windows, max_rows=60)

    def report(labels, reconstruction, seconds):
        normal = labels == 1
        output = {"windows": len(labels), "normal_windows": int(normal.sum()),
                  "normal_false_positive_rate": float(np.mean(reconstruction[normal] >= fit["threshold"])),
                  "mean_reconstruction_error": float(np.mean(reconstruction))}
        if np.any(~normal):
            output["labelled_anomaly_comparison"] = metrics(1 - labels, reconstruction, fit["threshold"], seconds=seconds)
        return output

    result = {
        "validation": report(validation.labels, validation_error, validation.monitored_seconds),
        "test": report(test.labels, test_error, test.monitored_seconds),
        "normal_validation_quantile": .95,
        "reconstruction_threshold": fit["threshold"], "latency": timing,
    }
    model.eval()
    output = BytesIO()
    torch.save(model.state_dict(), output)
    return output.getvalue(), "torch", result, fit


def load_weights(payload, fit):
    configure_torch()
    model = LSTMAutoencoder(fit["features"], fit["hidden"])
    model.load_state_dict(torch.load(BytesIO(payload), map_location="cpu", weights_only=True), strict=True)
    model.eval()
    return model


def analyze(model, windows, fit, names):
    model.eval()
    with torch.inference_mode():
        batch = _scaled(windows[:1], fit)
        reconstructed = model(batch)
        loss = (reconstructed - batch).square().mean(dim=1).cpu().numpy()[0]
        orig = batch[0].cpu().numpy()
        recon = reconstructed[0].cpu().numpy()
    overall = float(loss.mean())
    ranked = np.argsort(loss)[::-1][:4]
    top_idx = int(ranked[0])
    return {
        "score": overall / fit["threshold"],
        "reconstruction_error": overall,
        "threshold": fit["threshold"],
        "unusual": overall >= fit["threshold"],
        "affected_metrics": [{"metric": names[index], "error": float(loss[index])} for index in ranked],
        "top_metric": names[top_idx],
        "original_sequence": [round(float(v), 4) for v in orig[:, top_idx]],
        "reconstructed_sequence": [round(float(v), 4) for v in recon[:, top_idx]],
        "window_size": int(orig.shape[0]),
        "feature_count": int(orig.shape[1]),
        "hidden_units": int(fit["hidden"]),
    }
