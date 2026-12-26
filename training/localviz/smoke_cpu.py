"""Optional CPU integration check. Exercise the Trainer lifecycle on a tiny synthetic LoRA."""

import os
import tempfile
from pathlib import Path

import torch
import verify_state
from peft import LoraConfig, get_peft_model
from recover import checkpoint_state
from resume import arguments, guard
from transformers import Trainer, TrainerCallback


class Tiny(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.proj = torch.nn.Linear(4, 4)

    def forward(self, input_ids, labels):
        logits = self.proj(input_ids.float())
        return {"loss": ((logits - labels) ** 2).mean(), "logits": logits}


class StopAt700(TrainerCallback):
    def on_step_end(self, args, state, control, **kwargs):
        control.should_save = state.global_step == 700
        control.should_training_stop = control.should_save
        control.should_evaluate = False


def train(r, cb, path=None):
    m = get_peft_model(Tiny(), LoraConfig(r=16, lora_alpha=32, target_modules=["proj"]))
    args = arguments(r, False)
    args.load_best_model_at_end = False
    args.logging_steps = 700
    data = [{"input_ids": [1, 2, 3, 4], "labels": [1, 3, 2, 4]}] * 5967
    trainer = Trainer(model=m, args=args, train_dataset=data, eval_dataset=data[:2], callbacks=[cb])
    trainer.train(resume_from_checkpoint=str(path) if path else None)


if __name__ == "__main__":
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    torch.set_num_threads(1)
    verify_state.PARAMETERS = 16 * 8
    verify_state.TENSORS = 2
    with tempfile.TemporaryDirectory() as tmp:
        r = Path(tmp)
        train(r, StopAt700())
        path = r / "checkpoints/checkpoint-700"
        g = guard(path, 700)
        g.stop = True
        train(r, g, path)
        checkpoint_state(r / "checkpoints/checkpoint-701")
        print("Synthetic CPU recovery passed.")
