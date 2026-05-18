import time
import requests

# 事前に: ollama serve

OLLAMA_URL = "http://localhost:11434/api/generate"

models = [
    "qwen3:0.6b",
    "qwen3:1.7b",
    "qwen3:4b",
    "phi3:mini",
    "deepseek-r1:1.5b",
    "llama3.2:1b",
    "llama3.2:3b",
]

prompts = [
    "自己紹介して",
    "昨日見た映画めっちゃ良かったんだよね",
    "りんごを3個買って2個食べたらいくつ残る?",
    "pythonでtkinterを使った簡易なGUIプログラムを紹介して",
    "やばい、課題終わってない。y=tanxの微分ってどうなるっけ?",
    "太郎は花子より背が高い。花子は次郎より高い。誰が一番高い？",
    "日本の首都は？"
]


def query_ollama(model, prompt):
    start = time.time()

    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.7,
                }
            },
        )

        end = time.time()

        data = response.json()

        result = (
            data.get("response")
            or data.get("message", {}).get("content")
            or ""
        )

        return result, end - start

    except Exception as e:
        print("ERROR:", e)
        return "[ERROR]", time.time() - start


def main():
    with open("benchmark_results.txt", "w", encoding="utf-8") as f:
        for model in models:
            print(f"=== {model} ===")
            f.write(f"=== {model} ===\n")

            for prompt in prompts:
                print(f"Q: {prompt}")
                f.write(f"\nQ: {prompt}\n")

                answer, elapsed = query_ollama(model, prompt)

                f.write(f"Time: {elapsed:.2f} sec\n")
                f.write("Answer:\n")
                f.write(answer + "\n")

                f.write("-" * 40 + "\n")

                print(f"Time: {elapsed:.2f}s")
                print(answer)

            f.write("\n\n")


if __name__ == "__main__":
    main()