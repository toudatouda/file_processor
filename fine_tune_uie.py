
import argparse
import os
from functools import partial
import paddle
from paddlenlp.datasets import load_dataset
from paddlenlp.transformers import UIE, AutoTokenizer
from paddlenlp.trainer import PdArgumentParser, Trainer, TrainingArguments

def main():
    """
    Main function to run the UIE fine-tuning process.
    """
    parser = argparse.ArgumentParser(description="UIE Model Fine-tuning")
    parser.add_argument("--train_data", type=str, required=True, help="Path to the training data file (train.txt)")
    parser.add_argument("--dev_data", type=str, required=True, help="Path to the development/validation data file (dev.txt)")
    parser.add_argument("--save_dir", type=str, required=True, help="Directory to save the fine-tuned model")
    parser.add_argument("--model_name", type=str, default="uie-base", help="The base UIE model to fine-tune")
    parser.add_argument("--epochs", type=int, default=3, help="Number of training epochs")
    parser.add_argument("--learning_rate", type=float, default=1e-5, help="Learning rate for training")
    parser.add_argument("--batch_size", type=int, default=8, help="Training batch size")
    parser.add_argument("--max_seq_len", type=int, default=512, help="Maximum sequence length")

    args = parser.parse_args()

    print("Starting UIE Fine-tuning...")
    print(f"Configuration: {args}")

    # Set device
    paddle.set_device('cpu')

    # Load tokenizer
    tokenizer = AutoTokenizer.from_pretrained(args.model_name)

    # Load model
    model = UIE.from_pretrained(args.model_name)

    # Load datasets
    train_ds = load_dataset('json', data_files=args.train_data, lazy=False)
    dev_ds = load_dataset('json', data_files=args.dev_data, lazy=False)

    # Define training arguments
    training_args = TrainingArguments(
        output_dir=args.save_dir,
        num_train_epochs=args.epochs,
        learning_rate=args.learning_rate,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        evaluation_strategy="epoch",
        save_strategy="epoch",
        load_best_model_at_end=True,
        metric_for_best_model="eval_f1",
        greater_is_better=True,
        disable_tqdm=False,
    )

    # Define Trainer
    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=dev_ds,
        tokenizer=tokenizer,
    )

    # Start fine-tuning
    print("🚀 Training is starting!")
    trainer.train()

    # Save the final model
    trainer.save_model(os.path.join(args.save_dir, "best_model"))
    print(f"✅ Fine-tuning complete. Model saved to: {os.path.join(args.save_dir, 'best_model')}")

if __name__ == "__main__":
    main()
