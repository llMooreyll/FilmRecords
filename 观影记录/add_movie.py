import requests
import json
import os
import sys
import re
import io

# Fix Windows terminal encoding
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stdin = io.TextIOWrapper(sys.stdin.buffer, encoding='utf-8')

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

BANNER = r"""
  __  __            __  __ _
 |  \/  | _____   _|  \/  (_)_ __   ___ _ __
 | |\/| |/ _ \ \ / / |\/| | | '_ \ / _ \ '__|
 | |  | | (_) \ V /| |  | | | | | |  __/ |
 |_|  |_|\___/ \_/ |_|  |_|_|_| |_|\___|_|
"""

def visual_width(s):
    w = 0
    for c in s:
        if '⺀' <= c <= '鿿' or '＀' <= c <= '￯':
            w += 2
        else:
            w += 1
    return w


def box(lines):
    max_w = max(visual_width(l) for l in lines)
    pad = max_w + 2
    out = ["+" + "-" * pad + "+"]
    for line in lines:
        vw = visual_width(line)
        trailing = pad - vw - 1
        out.append("| " + line + " " * trailing + "|")
    out.append("+" + "-" * pad + "+")
    return "\n".join(out)


def status(tag, msg):
    return f"[{tag}] {msg}"


def load_config():
    if not os.path.exists(CONFIG_PATH):
        print(status("!!", "config.json not found, generating template..."))
        template = {
            "tmdb_api_key": "YOUR_API_KEY_HERE",
            "vault_path": "d:/Obsidian Vault",
            "movie_data_dir": "观影记录/文本数据",
            "image_dir": "观影记录/封面数据",
            "image_base_url": "https://image.tmdb.org/t/p/"
        }
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(template, f, indent=4, ensure_ascii=False)
        print(status("OK", f"Created {CONFIG_PATH}"))
        print("         Fill in your TMDB API Key and run again.")
        sys.exit(0)

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)

    if config["tmdb_api_key"] == "YOUR_API_KEY_HERE":
        print(status("!!", "TMDB API Key not configured."))
        print("         Edit config.json and set tmdb_api_key.")
        sys.exit(0)

    return config


class TMDBClient:
    BASE_URL = "https://api.themoviedb.org/3"

    def __init__(self, api_key, image_base_url):
        self.api_key = api_key
        self.image_base_url = image_base_url
        self.session = requests.Session()
        self.session.params["api_key"] = api_key

    def search_movie(self, query, language="zh-CN"):
        r = self.session.get(f"{self.BASE_URL}/search/movie", params={"query": query, "language": language})
        r.raise_for_status()
        return r.json().get("results", [])

    def get_movie_details(self, movie_id, language="zh-CN"):
        r = self.session.get(f"{self.BASE_URL}/movie/{movie_id}", params={"language": language})
        r.raise_for_status()
        return r.json()

    def get_movie_credits(self, movie_id, language="zh-CN"):
        r = self.session.get(f"{self.BASE_URL}/movie/{movie_id}/credits", params={"language": language})
        r.raise_for_status()
        return r.json()

    def get_alternative_titles(self, movie_id):
        r = self.session.get(f"{self.BASE_URL}/movie/{movie_id}/alternative_titles")
        r.raise_for_status()
        return r.json()

    def download_image(self, path, size, save_path):
        url = f"{self.image_base_url}{size}{path}"
        r = requests.get(url)
        r.raise_for_status()
        with open(save_path, "wb") as f:
            f.write(r.content)
        return save_path


def sanitize_filename(name):
    return re.sub(r'[\\/:*?"<>|]', '', name).strip()


def fetch_movie_data(client, movie_id):
    details = client.get_movie_details(movie_id)
    credits = client.get_movie_credits(movie_id)
    alt_titles = client.get_alternative_titles(movie_id)

    # 判断 original_title 是否包含中文
    orig_title = details.get("original_title", "")
    has_cjk = any('一' <= c <= '鿿' for c in orig_title)

    # 中文名：如果 original_title 含中文，直接用；否则从 alternative_titles 找 CN 条目
    if has_cjk:
        cn_title = orig_title
    else:
        cn_title = ""
        for t in alt_titles.get("titles", []):
            if t.get("iso_3166_1") == "CN":
                cn_title = t["title"]
                break
        if not cn_title:
            cn_title = details.get("title", orig_title)

    # 英文名：用英文 API 取 title
    en_details = client.get_movie_details(movie_id, language="en-US")
    en_title = en_details.get("title", "")
    # 如果英文名和中文名相同，说明没拿到英文名
    if en_title == cn_title or not en_title:
        en_title = orig_title if orig_title != cn_title else ""

    # 导演
    directors = [c["name"] for c in credits.get("crew", []) if c.get("job") == "Director"]
    director_str = " ".join(directors)

    # 简介：中文优先，英文 fallback
    overview = details.get("overview", "")
    if not overview:
        en_details = client.get_movie_details(movie_id, language="en-US")
        overview = en_details.get("overview", "暂无简介")

    # 上映年份
    release_date = details.get("release_date", "")
    release_year = release_date[:4] if release_date else ""

    # 时长
    runtime = details.get("runtime")
    runtime_str = f"{runtime}min" if runtime else ""

    # 图片路径
    poster_path = details.get("poster_path")
    backdrop_path = details.get("backdrop_path")

    return {
        "cn_title": cn_title,
        "en_title": en_title,
        "overview": overview,
        "release_year": release_year,
        "release_date": release_date,
        "runtime": runtime_str,
        "director": director_str,
        "poster_path": poster_path,
        "backdrop_path": backdrop_path,
    }


def generate_markdown(data, portrait_filename, land_filename, rating="", watch_date="", seq=""):
    # 简介转义双引号
    overview_escaped = data["overview"].replace('"', '\\"')

    # tags
    tags = ["观影记录"]
    if data["director"]:
        for d in data["director"].split():
            tags.append(d)

    tags_yaml = "\n".join(f"  - {t}" for t in tags)

    rating_line = f"评分: {rating}" if rating else "评分:"
    date_line = f"观影日期: {watch_date}" if watch_date else "观影日期:"
    seq_line = f"序号: {seq}" if seq else "序号:"

    content = f"""---
封面: "[[{portrait_filename}]]"
底图: "[[{land_filename}]]"
中文名: {data['cn_title']}
英文名: {data['en_title']}
{rating_line}
简介: "{overview_escaped}"
{date_line}
{seq_line}
tags:
{tags_yaml}
上映时间: "{data['release_year']}"
时长: {data['runtime']}
导演: {data['director']}
---
"""
    return content


def add_movie(query, config):
    client = TMDBClient(config["tmdb_api_key"], config["image_base_url"])
    data_dir = os.path.join(config["vault_path"], config["movie_data_dir"])
    image_dir = os.path.join(config["vault_path"], config["image_dir"])
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(image_dir, exist_ok=True)

    # 搜索
    print(status(">>", f"Searching: {query}"))
    results = client.search_movie(query)

    if not results:
        print(status("--", "No results found. Try a different keyword."))
        return

    # 展示结果
    count = min(len(results), 8)
    print()
    print(box([f"Hits: {len(results)}  |  Showing top {count}"]))

    for i, r in enumerate(results[:8]):
        title = r.get("title", "")
        orig = r.get("original_title", "")
        year = r.get("release_date", "")[:4]
        extra = f" / {orig}" if orig != title else ""
        label = f"[{i+1}]  {title}{extra}  ({year})"
        print(f"  {label}")

    # 选择
    choice = input("\n  Select [1-8] (Enter to cancel): ").strip()
    if not choice:
        print(status("--", "Aborted."))
        return

    try:
        idx = int(choice) - 1
        if idx < 0 or idx >= len(results):
            print(status("!!", "Invalid selection."))
            return
    except ValueError:
        print(status("!!", "Enter a number."))
        return

    selected = results[idx]
    movie_id = selected["id"]

    print(status(">>", f"Fetching data: {selected.get('title', '')} ..."))
    data = fetch_movie_data(client, movie_id)

    safe_name = sanitize_filename(data["cn_title"])

    # 下载图片
    portrait_filename = ""
    land_filename = ""

    if data["poster_path"]:
        portrait_filename = f"{safe_name}_portrait.webp"
        save_path = os.path.join(image_dir, portrait_filename)
        print(status(">>", "Downloading poster..."))
        client.download_image(data["poster_path"], "w500", save_path)

    if data["backdrop_path"]:
        land_filename = f"{safe_name}_land.webp"
        save_path = os.path.join(image_dir, land_filename)
        print(status(">>", "Downloading backdrop..."))
        client.download_image(data["backdrop_path"], "w1280", save_path)

    print(status("OK", "Images saved."))

    # 交互式填写
    print()
    print(box([
        f"{data['cn_title']} / {data['en_title']}",
        f"Director: {data['director']}  |  Year: {data['release_year']}  |  Runtime: {data['runtime']}",
        "Fill in below (Enter to skip):",
    ]))

    rating = input("  rating  [1-10] : ").strip()
    watch_date = input("  date    [yyyymmdd] : ").strip()
    # 自动格式化日期: 20260414 -> 2026-04-14
    if re.match(r'^\d{8}$', watch_date):
        watch_date = f"{watch_date[:4]}-{watch_date[4:6]}-{watch_date[6:8]}"
    seq = input("  seq     [#] : ").strip()

    # 生成 Markdown
    md_content = generate_markdown(data, portrait_filename, land_filename, rating, watch_date, seq)
    md_path = os.path.join(data_dir, f"{safe_name}.md")

    if os.path.exists(md_path):
        overwrite = input(f"\n  {safe_name}.md exists. Overwrite? [y/N]: ").strip().lower()
        if overwrite != 'y':
            print(status("--", "Aborted."))
            return

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)

    print()
    print(box([
        status("OK", "Note generated."),
        f"  {safe_name}.md",
        f"  {portrait_filename}",
        f"  {land_filename}",
    ]))


def main():
    config = load_config()
    print(BANNER)

    if len(sys.argv) > 1:
        query = " ".join(sys.argv[1:])
    else:
        query = input("  Movie title: ").strip()
        if not query:
            print(status("--", "Aborted."))
            return

    add_movie(query, config)


if __name__ == "__main__":
    main()
