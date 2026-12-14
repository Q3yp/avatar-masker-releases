#!/usr/bin/env python3
"""v3 Multi-platform Mobile + PC Desktop UI synthetic dataset generator with
pixel-accurate DOM bounding boxes AND random arbitrary user-snip cropping.

Covers 26 UI archetypes:
- Mobile Chinese & Global apps (WeChat, XHS feed/detail, Douyin video/comments, Weibo feed/comments,
  comments, social feed, Discord/Slack, contacts, forums, profiles, inbox, video watch)
- PC Desktop / Wide Web apps (XHS 4-5 col web masonry, WeChat/Feishu 2-pane PC client,
  Bilibili 4-5 col grid, Weibo/X 3-col desktop web, Douyin web, E-commerce/forum reviews)
- Targeted Hard-Negative UI pages (iOS/Android home screens, Control Center, File Manager,
  App Store/Music, E-commerce/Settings/Articles, Wide PC Web portals with nav/download buttons)
- Random arbitrary-aspect user-snip cropping (~55% of samples) so the model handles messy
  partial screenshots and 2D tiled inference natively.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import html
import io
import json
import random
import string
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter
from playwright.async_api import Browser, async_playwright
from tqdm import tqdm

ROOT = Path(__file__).resolve().parents[1]
RAW_AVATAR_DIR = ROOT / "data" / "raw" / "avatars"
SYNTH_DIR = ROOT / "data" / "synthetic"

# ---------------------------------------------------------------------------
# Expanded realistic identity & text pools (incl. 1-2 char CN + random ASCII!)
# ---------------------------------------------------------------------------

SHORT_CN_NAMES = [
    "云瑶", "阿七", "木木", "小陈", "清欢", "南栀", "大白", "安安", "七七", "小王",
    "林深", "苏打", "温茶", "陆离", "青禾", "星辞", "桃子", "糯米", "丸子", "柚子",
    "老周", "老刘", "阿哲", "小李", "陈", "林", "风", "鱼", "屿", "念", "柒", "霜",
    "小熊", "猫猫", "橘子", "早安", "晚风", "星河", "知秋", "初见", "北栀", "墨染",
]

CN_NAMES = [
    "林深见鹿", "一只爱吃橘子的猫", "张伟", "陈思雨", "小王不加班", "Momo",
    "七月流火", "阿哲同学", "李明_产品经理", "A001-房产顾问老周", "清风徐来",
    "半糖去冰", "程序员老刘", "北方的狼", "橘子汽水✨", "苏打水", "晚风轻踩着云朵",
    "周杰伦的奶茶", "匿名用户", "沈念", "陆景行", "顾言", "温书瑶", "许嘉木",
    "一碗热干面", "今天也要早睡", "烤冷面加双蛋", "大白兔奶糖", "摸鱼先锋",
    "设计部-小林", "后端-赵工", "运营小陈", "法务王姐", "测试_老孙", "风起洛阳",
    "星河滚烫", "云边有个小卖部", "山海皆可平", "Kimi_0824", "小熊软糖",
    "小红薯63A9F2", "旅行摄影师阿凯", "穿搭博主七七", "科技美学评测", "吃货小圆子",
    "每天一杯冰美式", "上海租房日记", "码农翻身记", "猫猫拯救世界", "草莓味气泡水",
    "t***8", "陈**", "m***2", "张**买", "匿名买家", "甜妹日记", "摄影师阿乐",
]

EN_NAMES = [
    "Alex Chen", "Sarah Jenkins", "Marcus Vance", "Elena Rostova", "David Kim",
    "Priya Patel", "Liam O'Connor", "Maya Lin", "Noah Takahashi", "Chloe Martin",
    "kuro_dev", "pixel_nomad", "rustacean99", "infra_bot", "cat_lover_42",
    "たなか", "さとう美咲", "김민수", "박지훈", "CyberFox🔥", "nightowl.js",
    "momo", "luna", "kai", "yuki", "zen", "leo99",
]

HANDLES = [
    "@alex_chen", "@sarahj_dev", "@kuro_99", "@m_takahashi", "@lin_shen",
    "@priya.codes", "@xiao_wang", "@design_maya", "@rust_daily", "@tea_time",
    "@owen_w", "@zoe_alvarez", "@chloe_m", "@cat_pic_bot", "@dev_liu",
    "@旅行摄影师阿凯", "@科技美学评测", "@橘子汽水", "@程序员老刘", "@吃货小圆子",
]

CN_MESSAGES = [
    "刚才那个需求文档我已经更新到最新版了，你看一下第三页的流程图有没有问题。",
    "收到，我下午两点前把测试环境部署好，到时候群里发链接。",
    "哈哈哈哈哈这个也太真实了，笑死我了。",
    "周末去不去爬山？天气预报说周六晴天，温度刚刚好。",
    "这个报错看起来像是 ONNX 导出的时候 dynamic axes 没对齐，我查一下日志。",
    "帮我带一杯冰美式，少冰不加糖，谢谢老板！",
    "已经转你微信了，查收一下哈。",
    "确实，上次我也在同一个坑里卡了半天，后来换了个思路一下就通了。",
    "请问一下这个链接怎么打不开了，是不是过期了？",
    "太强了，蹲一个后续测评，先收藏为敬！",
    "刚吃完午饭回来，稍等五分钟我拉个会议。",
    "这个配色看着挺舒服的，暗黑模式下对比度也很自然。",
    "好的没问题，明天上午十点准时同步进度。",
    "姐妹们这家店真的闭眼冲！周末排队人有点多建议早点去拿号～",
    "原图直出绝绝子，这个光影氛围感拉满了！求问是用什么相机拍的？",
    "终于有人把这件事讲清楚了，转发给家里人也看看。",
    "物流很快，包装完好无损，实物质感超出预期，已经回购第三次了！",
]

EN_MESSAGES = [
    "Just pushed the fix to main, can someone take a quick look at the CI logs?",
    "Makes total sense. Let's keep the API surface minimal for v1.",
    "Wait, does this work on iOS Safari as well or only desktop Chrome?",
    "Thanks for sharing! Bookmarked this for our sprint retrospective.",
    "Looks clean to me. Left two minor nits on error handling.",
    "Anyone up for coffee around 3pm?",
    "Reproduced on macOS 15, looks like a race condition during shutdown.",
    "Love the typography on this redesign, super crisp in dark mode.",
]

SHORT_TITLES = [
    "笑", "绝了", "打卡", "日常", "求助", "分享", "Vlog", "今日穿搭", "周末出逃", "太香了",
]

POST_TITLES = [
    "实测把检测模型塞进手机 CPU：从 400ms 压到 55ms 的全过程",
    "2026 年跨平台端侧推理框架横评：ONNX Runtime vs NCNN vs MNN",
    "求助：长截图缩放后小字完全糊了，大家一般怎么切块？",
    "周末在京都拍到的秋景，原图直出太治愈了",
    "独居女生的 30㎡ 奶油风小家改造，预算不到五千！",
    "上海外滩隐藏机位分享｜避开人群拍出电影感大片",
    "打工人 10 分钟快手减脂便当，一周不重样菜谱分享",
    "刚提车一个月真实感受，这几个优缺点一定要提前知道",
    "黄黑皮秋冬必吃榜第四十期｜闭眼入不踩雷",
    "甜妹必备！蝴蝶结双麻花辫音乐节甜酷发型教程",
    "168 45｜小基数臀腿日一天吃什么 Vlog",
    "粉丝寄 天使小熊老服装人测评做工细节",
    "提升战力算少东家给我们开放权限？",
    "今天去试了公司楼下新开的拉面店，汤底居然意外地不错",
]

DOUYIN_CAPTIONS = [
    "这个角度拍出来也太震撼了！你们觉得像不像电影画面 #摄影日常 #治愈风景",
    "教大家一个超实用的手机修图小技巧，30秒学会高级感调色 #修图教程 #干货分享",
    "家人们谁懂啊，我家猫今天居然学会自己开冰箱了哈哈哈哈 #萌宠日常 #猫咪",
    "花三分钟带你看完这次更新最值得关注的变化 #科技数码 #实用工具",
    "下班后在路边偶遇一家开了二十年的老面馆，味道真的绝了 #城市探店 #美食",
]

WEIBO_DEVICES = [
    "iPhone 16 Pro", "iPhone 15 Pro Max", "Xiaomi 15 Ultra", "HUAWEI Mate 70 Pro",
    "OPPO Find X8", "vivo X200 Pro", "微博网页版", "微博轻享版",
]

TIMES = [
    "刚刚", "2分钟前", "15分钟前", "1小时前", "3小时前", "昨天 14:23",
    "昨天 22:08", "09:41", "11:05", "18:30", "3天前", "2026-11-28",
    "2m", "18m", "2h", "5h", "Today at 14:20", "Yesterday at 9:15 AM", "Dec 8",
]

CLOCKS = ["09:41", "10:28", "12:05", "13:20", "15:47", "18:12", "21:33", "23:09"]
LOCATIONS = ["广东", "北京", "上海", "浙江", "江苏", "四川", "湖北", "福建", "日本", "新加坡"]
BADGES = ["作者", "UP", "LV6", "置顶", "管理员", "PRO", "OP", "MOD", "朋友"]
GROUP_TITLES = [
    "前端架构交流群 (128)", "项目冲刺组 (14)", "周末徒步小分队 (23)",
    "AI 端侧推理讨论群 (312)", "相亲相爱一家人 (9)", "#engineering-general",
    "#product-design", "产品研发同步群",
]
MONOGRAM_COLORS = [
    "#1677ff", "#52c41a", "#fa8c16", "#eb2f96", "#722ed1",
    "#13c2c2", "#f5222d", "#2f54eb", "#07c160", "#5865f2",
    "#d97706", "#059669", "#dc2626", "#4f46e5", "#0891b2",
]
ROLE_COLORS_DARK = ["#5865f2", "#57f287", "#fee75c", "#eb459e", "#ed4245", "#3ba55d", "#f1c40f", "#1abc9c", "#e67e22", "#ffffff"]
ROLE_COLORS_LIGHT = ["#4752c4", "#1f8b4c", "#c27c0e", "#ad1457", "#992d22", "#11806a", "#1f2937", "#111827"]
FONTS = [
    "'Microsoft YaHei', 'PingFang SC', 'Segoe UI', sans-serif",
    "'Segoe UI', 'Microsoft YaHei', system-ui, sans-serif",
    "'Noto Sans SC', 'Microsoft YaHei', Arial, sans-serif",
]


def random_gibberish_handle(rng: random.Random) -> str:
    """Realistic random lowercase/alphanumeric usernames like `sisbdbfj`, `xk9201`, `wx_a82f`."""
    kind = rng.random()
    if kind < 0.45:
        n = rng.randint(5, 10)
        return "".join(rng.choices(string.ascii_lowercase, k=n))
    if kind < 0.75:
        n = rng.randint(3, 6)
        return "".join(rng.choices(string.ascii_lowercase, k=n)) + str(rng.randint(10, 9999))
    return rng.choice(["momo_", "user_", "u_", "wx_", "xhs_"]) + "".join(
        rng.choices(string.ascii_lowercase + string.digits, k=rng.randint(4, 7))
    )


def pick_name(rng: random.Random, lang: str = "mix") -> str:
    r = rng.random()
    # Heavy boost for 1-2 char Chinese names and random lowercase ASCII handles!
    if r < 0.28:
        return rng.choice(SHORT_CN_NAMES)
    if r < 0.44:
        return random_gibberish_handle(rng)
    if lang == "cn":
        return rng.choice(CN_NAMES)
    if lang == "en":
        return rng.choice(EN_NAMES)
    return rng.choice(CN_NAMES if rng.random() < 0.72 else EN_NAMES)


def pick_title(rng: random.Random) -> str:
    return rng.choice(SHORT_TITLES) if rng.random() < 0.2 else rng.choice(POST_TITLES)


def pick_msg(rng: random.Random, lang: str = "mix") -> str:
    if lang == "cn":
        return rng.choice(CN_MESSAGES)
    if lang == "en":
        return rng.choice(EN_MESSAGES)
    return rng.choice(CN_MESSAGES if rng.random() < 0.74 else EN_MESSAGES)


# ---------------------------------------------------------------------------
# Avatar asset pool
# ---------------------------------------------------------------------------

class AvatarPool:
    def __init__(self, root_dir: Path) -> None:
        self.human: list[str] = self._load_dir(root_dir / "human")
        self.anime: list[str] = self._load_dir(root_dir / "anime")
        self.pet: list[str] = self._load_dir(root_dir / "pet")
        self.all_photos = self.human + self.anime + self.pet
        print(
            f"[AvatarPool] Loaded data URIs: human={len(self.human)}, "
            f"anime={len(self.anime)}, pet={len(self.pet)}"
        )

    @staticmethod
    def _load_dir(folder: Path) -> list[str]:
        if not folder.exists():
            return []
        uris: list[str] = []
        for p in sorted(folder.glob("*.jpg")):
            raw = p.read_bytes()
            b64 = base64.b64encode(raw).decode("ascii")
            uris.append(f"data:image/jpeg;base64,{b64}")
        return uris

    def random_photo(self, rng: random.Random) -> str:
        if self.all_photos:
            return rng.choice(self.all_photos)
        return self.make_svg_avatar(rng, "A")

    def make_svg_avatar(self, rng: random.Random, name: str) -> str:
        bg1 = rng.choice(MONOGRAM_COLORS)
        bg2 = rng.choice(MONOGRAM_COLORS)
        style = rng.choice(["monogram", "gradient_monogram", "silhouette"])
        ch = html.escape((name.lstrip("@") or "U")[0].upper())
        if style == "monogram":
            svg = (
                f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
                f"<rect width='100' height='100' fill='{bg1}'/>"
                f"<text x='50' y='54' dominant-baseline='middle' text-anchor='middle' "
                f"fill='#fff' font-family='sans-serif' font-size='46' font-weight='600'>{ch}</text></svg>"
            )
        elif style == "gradient_monogram":
            svg = (
                f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
                f"<defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
                f"<stop offset='0%' stop-color='{bg1}'/><stop offset='100%' stop-color='{bg2}'/></linearGradient></defs>"
                f"<rect width='100' height='100' fill='url(#g)'/>"
                f"<text x='50' y='54' dominant-baseline='middle' text-anchor='middle' "
                f"fill='#fff' font-family='sans-serif' font-size='44' font-weight='700'>{ch}</text></svg>"
            )
        else:
            svg = (
                f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
                f"<rect width='100' height='100' fill='{bg1}'/>"
                f"<circle cx='50' cy='37' r='17' fill='rgba(255,255,255,0.88)'/>"
                f"<path d='M20 92 C20 68 80 68 80 92 Z' fill='rgba(255,255,255,0.88)'/></svg>"
            )
        b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        return f"data:image/svg+xml;base64,{b64}"

    def sample_avatar(self, rng: random.Random, name: str) -> str:
        r = rng.random()
        if r < 0.38 and self.human:
            return rng.choice(self.human)
        if r < 0.70 and self.anime:
            return rng.choice(self.anime)
        if r < 0.90 and self.pet:
            return rng.choice(self.pet)
        return self.make_svg_avatar(rng, name)


def avatar_tag(uri: str, size: int, radius: str, extra_style: str = "") -> str:
    return (
        f"<img data-mask='avatar' src='{uri}' "
        f"style='width:{size}px;height:{size}px;min-width:{size}px;object-fit:cover;"
        f"border-radius:{radius};display:block;flex-shrink:0;{extra_style}'/>"
    )


def group_avatar_tag(rng: random.Random, pool: AvatarPool, size: int, radius: str, dark: bool) -> str:
    """WeChat-style 2x2 or 3x3 tiled mini-avatar square for group chats."""
    grid = rng.choice([2, 3, 3])
    bg = "#3a3a3e" if dark else "#dddfe3"
    pad = 2
    gap = 1
    cell = max(4, (size - pad * 2 - gap * (grid - 1)) // grid)
    tiles = "".join(
        f"<img src='{pool.sample_avatar(rng, pick_name(rng))}' "
        f"style='width:{cell}px;height:{cell}px;object-fit:cover;display:block;border-radius:1px;'/>"
        for _ in range(grid * grid)
    )
    return (
        f"<div data-mask='avatar' style='width:{size}px;height:{size}px;min-width:{size}px;"
        f"background:{bg};border-radius:{radius};padding:{pad}px;display:grid;"
        f"grid-template-columns:repeat({grid},{cell}px);gap:{gap}px;align-content:center;"
        f"justify-content:center;overflow:hidden;flex-shrink:0;'>{tiles}</div>"
    )


WECOM_ORGS = [
    "@星云金融", "@字节跳动", "@腾讯科技", "@阿里巴巴", "@华为技术",
    "@美团点评", "@小红书", "@京东零售", "@网易游戏", "@中金公司", "@商汤科技",
]


def uname_tag(text: str, style: str = "") -> str:
    return f"<span data-mask='username' style='display:inline;white-space:nowrap;{style}'>{html.escape(text)}</span>"


def uname_wrap_tag(text: str, style: str = "") -> str:
    return f"<span data-mask='username' style='display:inline-block;word-break:break-all;{style}'>{html.escape(text)}</span>"


BRAND_MARKS = ["A\\", "AI", "OS", "ML", "X", "NY", "WS", "TC", "GH", "NV"]
COMPANY_AUTHORS = [
    "华东瑞达机械设备有限公司",
    "杭州西湖智造科技有限公司",
    "深圳星河精密设备有限公司",
    "北京云帆人工智能研究院",
    "苏州青禾生物工程有限公司",
    "成都蜀道农牧自动化装备",
    "广州白云跨境供应链中心",
    "南京紫金山开源实验室",
]


def make_brand_square_avatar(rng: random.Random) -> str:
    mark = html.escape(rng.choice(BRAND_MARKS))
    bg, fg = rng.choice([("#f1efe9", "#141413"), ("#111827", "#ffffff"), ("#0f172a", "#38bdf8"), ("#ffffff", "#111111"), ("#16a34a", "#ffffff")])
    svg = (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
        f"<rect width='100' height='100' fill='{bg}'/>"
        f"<text x='50' y='54' dominant-baseline='middle' text-anchor='middle' "
        f"fill='{fg}' font-family='sans-serif' font-size='44' font-weight='800'>{mark}</text></svg>"
    )
    b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def wecom_uname_tag(name: str, org: str, style: str = "", org_color: str = "#e59a3a") -> str:
    return (
        f"<span data-mask='username' style='display:inline;white-space:nowrap;{style}'>"
        f"{html.escape(name)} <span style='color:{org_color};font-weight:400;'>{html.escape(org)}</span></span>"
    )


def mobile_status_bar_html(rng: random.Random, dark: bool, overlay: bool = False, bg: str = "") -> str:
    is_ios = rng.random() < 0.6
    fg = "#ffffff" if dark else "#111111"
    bar_bg = "transparent" if overlay else (bg or ("#111111" if dark else "#ffffff"))
    pos = "position:fixed;top:0;left:0;right:0;z-index:50;" if overlay else "position:sticky;top:0;z-index:50;"
    clock = rng.choice(CLOCKS)
    batt = rng.randint(18, 99)
    net = rng.choice(["5G", "Wi-Fi", "5G", "4G"])
    if is_ios:
        island = (
            "<div style='width:92px;height:24px;background:#000;border-radius:14px;'></div>"
            if rng.random() < 0.65
            else "<div style='width:12px;height:12px;background:#000;border-radius:50%;opacity:0.85;'></div>"
        )
        return (
            f"<div style='{pos}height:40px;background:{bar_bg};color:{fg};padding:0 18px;"
            f"display:flex;align-items:center;justify-content:space-between;font-size:13px;font-weight:600;'>"
            f"<span>{clock}</span>{island}"
            f"<div style='display:flex;align-items:center;gap:5px;font-size:11px;'>"
            f"<span>▂▄▆█</span><span>{net}</span>"
            f"<span style='border:1px solid {fg};border-radius:3px;padding:0 3px;font-size:10px;'>{batt}</span>"
            f"</div></div>"
        )
    return (
        f"<div style='{pos}height:30px;background:{bar_bg};color:{fg};padding:0 14px;"
        f"display:flex;align-items:center;justify-content:space-between;font-size:12px;font-weight:500;'>"
        f"<div style='display:flex;align-items:center;gap:6px;'><span>{clock}</span><span style='opacity:0.75;font-size:11px;'>微信 · 通知</span></div>"
        f"<div style='width:11px;height:11px;border-radius:50%;background:#000;'></div>"
        f"<div style='display:flex;align-items:center;gap:5px;font-size:11px;'><span>{net}</span><span>▂▄▆</span><span>{batt}%</span></div></div>"
    )


def mobile_home_bar_html(rng: random.Random, dark: bool, overlay: bool = False) -> str:
    is_ios = rng.random() < 0.68
    pill_color = "rgba(255,255,255,0.85)" if dark else "rgba(0,0,0,0.82)"
    if is_ios:
        bg = "transparent" if overlay else ("#111111" if dark else "#ffffff")
        return (
            f"<div style='position:fixed;bottom:0;left:0;right:0;z-index:50;height:18px;background:{bg};"
            f"display:flex;align-items:center;justify-content:center;pointer-events:none;'>"
            f"<div style='width:126px;height:4px;border-radius:3px;background:{pill_color};'></div></div>"
        )
    bg = "rgba(0,0,0,0.9)" if dark else "#f7f7f7"
    fg = "#bbbbbb" if dark else "#555555"
    return (
        f"<div style='position:fixed;bottom:0;left:0;right:0;z-index:50;height:30px;background:{bg};color:{fg};"
        f"display:flex;align-items:center;justify-content:space-around;font-size:14px;'>"
        f"<span>◁</span><span>○</span><span>▢</span></div>"
    )


def base_page(body_html: str, css: str, bg: str, fg: str, font_family: str, status_bar: str = "", home_bar: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/><style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: 100%; min-height: 100%; background: {bg}; color: {fg}; font-family: {font_family}; -webkit-font-smoothing: antialiased; overflow-x: hidden; }}
{css}
</style></head><body>{status_bar}{body_html}{home_bar}</body></html>"""


def maybe_mobile_chrome(rng: random.Random, width: int, dark: bool, overlay_top: bool = False, top_bg: str = "", overlay_bottom: bool = False) -> tuple[str, str]:
    if width <= 500 and rng.random() < 0.78:
        return (
            mobile_status_bar_html(rng, dark=dark, overlay=overlay_top, bg=top_bg),
            mobile_home_bar_html(rng, dark=dark, overlay=overlay_bottom),
        )
    return "", ""


# ---------------------------------------------------------------------------
# 7 NEW v3 PC Desktop & Multi-Column Archetypes
# ---------------------------------------------------------------------------

def render_xhs_web_desktop(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """小红书 PC 网页版：4-5列深/浅色瀑布流 + 顶部分类栏/下载小红书按钮 + 单字标题 + 1-2字短名/小写英文名 + 右下悬浮圆按钮."""
    dark = rng.random() < 0.55
    bg = "#0a0a0a" if dark else "#ffffff"
    pill_bg = "#1e1e1e" if dark else "#f5f5f5"
    fg = "#f0f0f0" if dark else "#222222"
    sub = "#9a9a9a" if dark else "#666666"
    show_left = rng.random() < 0.35
    n_cols = 4 if (show_left or width < 1300) else 5

    cats = ["推荐", "穿搭", "美食", "彩妆", "影视", "KPOP", "职场", "情感", "家居", "游戏", "旅行", "健身", "视频"]
    active_cat = rng.choice(["推荐", "穿搭", "美食", "旅行"])
    cat_pills = "".join(
        f"<span style='padding:6px 14px;border-radius:18px;font-size:14px;"
        f"background:{pill_bg if c==active_cat else 'transparent'};"
        f"color:{fg if c==active_cat else sub};font-weight:{'600' if c==active_cat else '400'};'>{c}</span>"
        for c in cats
    )
    top_bar = (
        f"<div style='display:flex;align-items:center;justify-content:space-between;padding:14px 20px 12px;'>"
        f"<div style='display:flex;align-items:center;gap:6px;overflow:hidden;'>{cat_pills}</div>"
        f"<span style='font-size:14px;color:{sub};white-space:nowrap;margin-left:12px;'>{rng.choice(['下载小红书', '创作中心', '业务合作', '登录'])}</span>"
        f"</div>"
    )

    def make_col() -> str:
        cards = []
        for _ in range(3):
            name = pick_name(rng, "mix")
            av = pool.sample_avatar(rng, name)
            cover = pool.random_photo(rng)
            img_h = rng.choice([170, 215, 260, 305, 340])
            title = pick_title(rng)
            likes = rng.choice([str(rng.randint(15, 3200)), f"{rng.randint(1,9)}.{rng.randint(0,9)}万"])
            av_sz = rng.choice([18, 20, 22])
            play_badge = (
                "<div style='position:absolute;top:10px;right:10px;width:24px;height:24px;border-radius:50%;background:rgba(0,0,0,0.45);color:#fff;font-size:11px;display:flex;align-items:center;justify-content:center;'>▶</div>"
                if rng.random() < 0.5
                else ""
            )
            cards.append(
                f"<div style='margin-bottom:20px;'>"
                f"<div style='position:relative;border-radius:12px;overflow:hidden;border:1px solid rgba(255,255,255,0.08);'>"
                f"<img src='{cover}' style='width:100%;height:{img_h}px;object-fit:cover;display:block;'/>{play_badge}</div>"
                f"<div style='padding:9px 4px 0;'>"
                f"<div style='font-size:14px;line-height:1.4;color:{fg};display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;'>{html.escape(title)}</div>"
                f"<div style='display:flex;align-items:center;justify-content:space-between;margin-top:8px;gap:6px;'>"
                f"<div style='display:flex;align-items:center;gap:6px;min-width:0;overflow:hidden;'>"
                f"{avatar_tag(av, av_sz, '50%')}"
                f"{uname_tag(name, f'font-size:12px;color:{sub};')}"
                f"</div>"
                f"<span style='font-size:12px;color:{sub};flex-shrink:0;'>♡ {likes}</span>"
                f"</div></div></div>"
            )
        return "".join(cards)

    cols_html = "".join(f"<div style='flex:1;min-width:0;'>{make_col()}</div>" for _ in range(n_cols))
    left_nav = ""
    if show_left:
        me = pick_name(rng, "cn")
        me_av = pool.sample_avatar(rng, me)
        left_nav = (
            f"<div style='width:185px;padding:18px 14px;flex-shrink:0;display:flex;flex-direction:column;gap:14px;font-size:15px;'>"
            f"<div style='font-size:20px;font-weight:800;color:#ff2442;margin-bottom:8px;'>小红书</div>"
            f"<div style='padding:8px 12px;border-radius:20px;background:{pill_bg};font-weight:600;'>发现</div>"
            f"<div style='padding:8px 12px;color:{sub};'>发布</div>"
            f"<div style='padding:8px 12px;color:{sub};'>通知</div>"
            f"<div style='display:flex;align-items:center;gap:8px;padding:8px 12px;'>{avatar_tag(me_av, 24, '50%')}{uname_tag(me, f'font-size:14px;color:{fg};')}</div>"
            f"</div>"
        )

    float_btns = (
        f"<div style='position:fixed;right:20px;bottom:28px;display:flex;flex-direction:column;gap:10px;z-index:20;'>"
        f"<div style='width:38px;height:38px;border-radius:50%;background:{pill_bg};border:1px solid rgba(255,255,255,0.12);color:{fg};display:flex;align-items:center;justify-content:center;font-size:15px;'>🖼</div>"
        f"<div style='width:38px;height:38px;border-radius:50%;background:{pill_bg};border:1px solid rgba(255,255,255,0.12);color:{fg};display:flex;align-items:center;justify-content:center;font-size:15px;'>↻</div>"
        f"</div>"
    )
    body = (
        f"<div style='display:flex;min-height:{height}px;'>{left_nav}"
        f"<div style='flex:1;min-width:0;'>{top_bar}"
        f"<div style='display:flex;gap:18px;padding:4px 20px 30px;align-items:flex-start;'>{cols_html}</div>"
        f"</div></div>{float_btns}"
    )
    return base_page(body, "", bg, fg, rng.choice(FONTS))


def render_wechat_pc_desktop(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """微信/飞书/QQ PC 双栏客户端：左侧会话列表 + 右侧聊天区同屏."""
    dark = rng.random() < 0.35
    rail_bg = "#1e1e1e" if dark else "#2e2e2e"
    list_bg = "#252526" if dark else "#f7f7f7"
    chat_bg = "#191919" if dark else "#f5f5f5"
    fg = "#e5e5e5" if dark else "#191919"
    sub = "#888888" if dark else "#999999"
    border = "#2d2d2d" if dark else "#e5e5e5"
    bubble_in = "#2c2c2c" if dark else "#ffffff"
    bubble_out = "#2a7e4a" if dark else "#95ec69"
    bubble_out_fg = "#ffffff" if dark else "#111111"
    av_rad = rng.choice(["4px", "6px", "50%"])

    me_name = pick_name(rng)
    me_av = pool.sample_avatar(rng, me_name)

    # Left conversation list (WeChat 4.0 PC: vivid green/blue/gray active row, 3x3 group avatars, WeCom @org, preview sender)
    active_idx = rng.randint(0, 3)
    active_theme = rng.choice(["green", "green", "green", "blue", "gray", "gray"])
    convs = []
    for i in range(max(9, height // 64)):
        is_grp_row = rng.random() < 0.35
        is_wecom = (not is_grp_row) and (rng.random() < 0.24)
        row_title = rng.choice(GROUP_TITLES) if is_grp_row else pick_name(rng)
        av_html = (
            group_avatar_tag(rng, pool, 38, av_rad, dark)
            if is_grp_row and rng.random() < 0.72
            else avatar_tag(pool.sample_avatar(rng, row_title), 38, av_rad)
        )
        is_sel = i == active_idx
        if is_sel:
            if active_theme == "green":
                sel_bg, name_col, sub_col, org_col = rng.choice(["#07c160", "#0aa356"]), "#ffffff", "rgba(255,255,255,0.82)", "#fef08a"
            elif active_theme == "blue":
                sel_bg, name_col, sub_col, org_col = "#1677ff", "#ffffff", "rgba(255,255,255,0.82)", "#fde68a"
            else:
                sel_bg, name_col, sub_col, org_col = ("#343436" if dark else "#dcdcdc"), fg, sub, "#e59a3a"
        else:
            sel_bg, name_col, sub_col, org_col = "transparent", fg, sub, "#e59a3a"

        title_html = (
            wecom_uname_tag(row_title, rng.choice(WECOM_ORGS), f"font-size:13px;font-weight:500;color:{name_col};", org_col)
            if is_wecom
            else uname_tag(row_title, f"font-size:13px;font-weight:500;color:{name_col};")
        )
        if is_grp_row and rng.random() < 0.68:
            sender = pick_name(rng, "cn")
            preview_html = (
                f"{uname_tag(sender, f'font-size:11px;color:{sub_col};')}"
                f"<span style='font-size:11px;color:{sub_col};'>: {html.escape(rng.choice(['[图片]', '[文件]', pick_msg(rng)[:14]]))}</span>"
            )
        else:
            preview_html = f"<span style='font-size:11px;color:{sub_col};'>{html.escape(pick_msg(rng)[:18])}</span>"

        convs.append(
            f"<div style='display:flex;align-items:center;gap:10px;padding:10px 12px;background:{sel_bg};'>"
            f"{av_html}"
            f"<div style='flex:1;min-width:0;'>"
            f"<div style='display:flex;justify-content:space-between;align-items:center;gap:6px;'>"
            f"<div style='overflow:hidden;text-overflow:ellipsis;white-space:nowrap;'>{title_html}</div>"
            f"<span style='font-size:10px;color:{sub_col};flex-shrink:0;'>{rng.choice(TIMES)}</span></div>"
            f"<div style='white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:3px;'>{preview_html}</div>"
            f"</div></div>"
        )

    # Right chat pane: ALWAYS mask header (both 1-on-1 contact name and private group title!)
    is_group = rng.random() < 0.5
    header_text = rng.choice(GROUP_TITLES) if is_group else pick_name(rng)
    peer_header = uname_tag(header_text, f"font-size:15px;font-weight:600;color:{fg};")
    peers = [(pick_name(rng), "") for _ in range(5)]
    peers = [(n, pool.sample_avatar(rng, n)) for n, _ in peers]
    msgs = []
    for i in range(max(7, height // 88)):
        if i % 3 == 0:
            msgs.append(f"<div style='text-align:center;font-size:11px;color:{sub};margin:8px 0;'>{rng.choice(TIMES)}</div>")
        if rng.random() < 0.35:
            msgs.append(
                f"<div style='display:flex;justify-content:flex-end;gap:10px;margin:10px 20px;'>"
                f"<div style='background:{bubble_out};color:{bubble_out_fg};padding:8px 12px;border-radius:6px;font-size:13px;max-width:440px;line-height:1.45;'>{html.escape(pick_msg(rng))}</div>"
                f"{avatar_tag(me_av, 34, av_rad)}</div>"
            )
        else:
            pn, pav = rng.choice(peers)
            nick = f"<div style='margin-bottom:2px;'>{uname_tag(pn, f'font-size:11px;color:{sub};')}</div>" if is_group else ""
            msgs.append(
                f"<div style='display:flex;align-items:flex-start;gap:10px;margin:10px 20px;'>"
                f"{avatar_tag(pav, 34, av_rad)}"
                f"<div>{nick}<div style='background:{bubble_in};color:{fg};padding:8px 12px;border-radius:6px;font-size:13px;max-width:440px;line-height:1.45;'>{html.escape(pick_msg(rng))}</div></div></div>"
            )

    framed = rng.random() < 0.35
    win_h = height - 60 if framed else height
    inner_win = f"""
    <div style='display:flex;height:{win_h}px;overflow:hidden;{"border-radius:8px;border:1px solid #333;box-shadow:0 16px 40px rgba(0,0,0,0.45);" if framed else ""}'>
      <div style='width:54px;background:{rail_bg};display:flex;flex-direction:column;align-items:center;padding-top:16px;gap:18px;flex-shrink:0;'>
        {avatar_tag(me_av, 34, av_rad)}
        <span style='color:#07c160;font-size:18px;'>💬</span>
        <span style='color:#888;font-size:18px;'>👤</span>
        <span style='color:#888;font-size:18px;'>📁</span>
      </div>
      <div style='width:255px;background:{list_bg};border-right:1px solid {border};flex-shrink:0;overflow:hidden;'>
        <div style='padding:12px;border-bottom:1px solid {border};display:flex;align-items:center;gap:8px;'>
          <div style='flex:1;background:{bubble_in};border-radius:5px;padding:5px 10px;font-size:12px;color:{sub};'>🔍 搜索</div>
          <span style='width:24px;height:24px;border-radius:5px;background:{bubble_in};display:flex;align-items:center;justify-content:center;color:{sub};font-size:14px;'>+</span>
        </div>
        {''.join(convs)}
      </div>
      <div style='flex:1;background:{chat_bg};display:flex;flex-direction:column;min-width:0;'>
        <div style='height:50px;border-bottom:1px solid {border};display:flex;align-items:center;justify-content:space-between;padding:0 20px;'>
          {peer_header}
          <span style='color:{sub};font-size:14px;letter-spacing:6px;'>— □ ×</span>
        </div>
        <div style='flex:1;overflow:hidden;padding:8px 0;'>{''.join(msgs)}</div>
        <div style='height:110px;border-top:1px solid {border};padding:10px 18px;font-size:12px;color:{sub};'>输入消息…</div>
      </div>
    </div>
    """
    body = f"<div style='padding:30px 44px;background:#0d1016;height:{height}px;'>{inner_win}</div>" if framed else inner_win
    return base_page(body, "", chat_bg, fg, rng.choice(FONTS))


def render_bilibili_web_desktop(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """B站 PC 首页多列视频网格：大图封面 + 粗体标题 + 底部小 UP 图标与作者名（无头像，纯文本用户名！）."""
    dark = rng.random() < 0.35
    bg = "#141416" if dark else "#ffffff"
    fg = "#f0f0f0" if dark else "#18191c"
    sub = "#8a8d93" if dark else "#9499a0"
    border = "#28282c" if dark else "#f1f2f3"
    cols = 4 if width < 1300 else 5

    me = pick_name(rng, "cn")
    me_av = pool.sample_avatar(rng, me)
    nav = (
        f"<div style='display:flex;align-items:center;justify-content:space-between;padding:12px 24px;border-bottom:1px solid {border};'>"
        f"<div style='display:flex;gap:18px;font-size:14px;font-weight:500;'><span>首页</span><span>番剧</span><span>直播</span><span>游戏中心</span><span>会员购</span></div>"
        f"<div style='display:flex;align-items:center;gap:12px;'>"
        f"{avatar_tag(me_av, 32, '50%')}"
        f"<span style='background:#fb7299;color:#fff;padding:5px 14px;border-radius:8px;font-size:13px;'>投稿</span>"
        f"</div></div>"
    )

    cards = []
    for _ in range(cols * 3):
        up = pick_name(rng, "mix")
        cover = pool.random_photo(rng)
        cards.append(
            f"<div>"
            f"<div style='position:relative;border-radius:8px;overflow:hidden;'>"
            f"<img src='{cover}' style='width:100%;aspect-ratio:16/10;object-fit:cover;display:block;'/>"
            f"<div style='position:absolute;bottom:6px;right:6px;background:rgba(0,0,0,0.65);color:#fff;font-size:11px;padding:1px 5px;border-radius:4px;'>{rng.randint(2,28)}:{rng.randint(10,59)}</div>"
            f"</div>"
            f"<div style='font-size:14px;font-weight:500;line-height:1.4;margin-top:7px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;'>{html.escape(pick_title(rng))}</div>"
            f"<div style='display:flex;align-items:center;gap:5px;margin-top:5px;font-size:12px;color:{sub};'>"
            f"<span style='border:1px solid {sub};border-radius:3px;padding:0 2px;font-size:9px;'>UP</span>"
            f"{uname_tag(up, f'font-size:12px;color:{sub};')}"
            f"<span>· {rng.choice(TIMES)}</span></div></div>"
        )
    grid = f"<div style='display:grid;grid-template-columns:repeat({cols},1fr);gap:18px 16px;padding:18px 24px;'>{''.join(cards)}</div>"
    return base_page(nav + grid, "", bg, fg, rng.choice(FONTS))


def render_weibo_web_desktop(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """微博 / X / 知乎 PC 宽屏三栏网页：左导航 + 中间信息流 + 右侧热搜/推荐关注."""
    dark = rng.random() < 0.4
    bg = "#0f1014" if dark else "#f2f3f5"
    card = "#1a1b20" if dark else "#ffffff"
    fg = "#eceef2" if dark else "#1f2328"
    sub = "#8e939e" if dark else "#848994"
    border = "#2a2c34" if dark else "#e8eaee"

    posts = []
    for _ in range(4):
        n = pick_name(rng)
        av = pool.sample_avatar(rng, n)
        is_vip = rng.random() < 0.55
        n_col = "#f26d1f" if is_vip else fg
        media = ""
        if rng.random() < 0.6:
            pics = "".join(
                f"<img src='{pool.random_photo(rng)}' style='width:100%;aspect-ratio:1/1;object-fit:cover;border-radius:6px;display:block;'/>"
                for _ in range(3)
            )
            media = f"<div style='display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:10px;max-width:390px;'>{pics}</div>"
        posts.append(
            f"<div style='background:{card};border-radius:10px;padding:16px;margin-bottom:12px;border:1px solid {border};'>"
            f"<div style='display:flex;align-items:center;gap:10px;'>"
            f"{avatar_tag(av, 42, '50%')}"
            f"<div><div>{uname_tag(n, f'font-size:15px;font-weight:700;color:{n_col};')}</div>"
            f"<div style='font-size:12px;color:{sub};margin-top:2px;'>{rng.choice(TIMES)} 来自 {rng.choice(WEIBO_DEVICES)}</div></div></div>"
            f"<div style='font-size:14px;line-height:1.6;margin-top:10px;'>{html.escape(pick_msg(rng))}</div>"
            f"{media}</div>"
        )

    # Right sidebar with both hot topics (hard negative text) and recommended users (avatar + username)
    recs = []
    for _ in range(4):
        rn = pick_name(rng)
        rav = pool.sample_avatar(rng, rn)
        recs.append(
            f"<div style='display:flex;align-items:center;justify-content:space-between;padding:8px 0;'>"
            f"<div style='display:flex;align-items:center;gap:8px;'>{avatar_tag(rav, 34, '50%')}{uname_tag(rn, 'font-size:13px;font-weight:600;')}</div>"
            f"<span style='font-size:12px;color:#ff8200;border:1px solid #ff8200;padding:2px 10px;border-radius:12px;'>关注</span></div>"
        )
    hot = "".join(
        f"<div style='padding:6px 0;font-size:13px;color:{fg};'>{i+1}. {html.escape(rng.choice(POST_TITLES)[:18])}</div>"
        for i in range(5)
    )

    body = f"""
    <div style='display:flex;justify-content:center;gap:18px;padding:16px 24px;'>
      <div style='width:170px;flex-shrink:0;display:flex;flex-direction:column;gap:10px;font-size:15px;font-weight:600;'>
        <div style='padding:8px 12px;border-radius:8px;background:{card};'>首页推荐</div>
        <div style='padding:8px 12px;color:{sub};'>热门榜单</div>
        <div style='padding:8px 12px;color:{sub};'>视频流</div>
        <div style='padding:8px 12px;color:{sub};'>消息通知</div>
      </div>
      <div style='width:580px;flex-shrink:0;'>{''.join(posts)}</div>
      <div style='width:270px;flex-shrink:0;display:flex;flex-direction:column;gap:12px;'>
        <div style='background:{card};border-radius:10px;padding:14px;border:1px solid {border};'>
          <div style='font-size:15px;font-weight:700;margin-bottom:8px;'>实时热搜</div>{hot}
        </div>
        <div style='background:{card};border-radius:10px;padding:14px;border:1px solid {border};'>
          <div style='font-size:15px;font-weight:700;margin-bottom:6px;'>你可能感兴趣的人</div>{''.join(recs)}
        </div>
      </div>
    </div>
    """
    return base_page(body, "", bg, fg, rng.choice(FONTS))


def render_douyin_web_desktop(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """抖音 PC 网页版：左侧横屏视频 + 右侧评论栏."""
    bg = "#161823"
    panel = "#1e202d"
    fg = "#f1f1f2"
    sub = "#8f929c"
    border = "#2c2f3f"

    author = pick_name(rng, "cn")
    author_av = pool.sample_avatar(rng, author)
    comments = []
    for _ in range(max(7, height // 92)):
        cn = pick_name(rng, "mix")
        cav = pool.sample_avatar(rng, cn)
        comments.append(
            f"<div style='display:flex;gap:10px;padding:10px 14px;'>"
            f"{avatar_tag(cav, 32, '50%')}"
            f"<div style='flex:1;min-width:0;'>"
            f"<div>{uname_tag(cn, f'font-size:12px;color:{sub};font-weight:500;')}</div>"
            f"<div style='font-size:13px;line-height:1.45;margin-top:3px;'>{html.escape(pick_msg(rng, 'cn'))}</div>"
            f"<div style='font-size:11px;color:{sub};margin-top:4px;'>{rng.choice(TIMES)} · {rng.choice(LOCATIONS)}</div>"
            f"</div></div>"
        )

    body = f"""
    <div style='display:flex;height:{height}px;overflow:hidden;'>
      <div style='flex:1;position:relative;background:#000;'>
        <img src='{pool.random_photo(rng)}' style='width:100%;height:100%;object-fit:cover;filter:brightness(0.82);'/>
        <div style='position:absolute;left:22px;bottom:26px;right:90px;color:#fff;text-shadow:0 1px 4px rgba(0,0,0,0.8);'>
          <div style='display:flex;align-items:center;gap:10px;margin-bottom:8px;'>
            {avatar_tag(author_av, 42, '50%', 'border:2px solid #fff;')}
            {uname_tag(f"@{author}", 'font-size:16px;font-weight:700;color:#fff;')}
          </div>
          <div style='font-size:14px;line-height:1.5;'>{html.escape(rng.choice(DOUYIN_CAPTIONS))}</div>
        </div>
      </div>
      <div style='width:340px;background:{panel};border-left:1px solid {border};flex-shrink:0;overflow:hidden;'>
        <div style='padding:14px 16px;border-bottom:1px solid {border};font-size:14px;font-weight:600;'>全部评论 ({rng.randint(120, 4800)})</div>
        {''.join(comments)}
      </div>
    </div>
    """
    return base_page(body, "", bg, fg, rng.choice(FONTS))


def render_ecommerce_reviews(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """淘宝/闲鱼/豆瓣/贴吧 买家评价与讨论列表（含星号匿名短名与晒图硬负样本）."""
    dark = rng.random() < 0.25
    bg = "#141416" if dark else "#f7f8fa"
    card = "#1e1e22" if dark else "#ffffff"
    fg = "#f0f0f0" if dark else "#1f2328"
    sub = "#8e8e93" if dark else "#8c8c8c"
    border = "#2a2a2e" if dark else "#eeeeee"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=card)

    items = []
    for _ in range(max(4, height // 170)):
        n = pick_name(rng, "cn")
        av = pool.sample_avatar(rng, n)
        pics = ""
        if rng.random() < 0.5:
            pics = (
                f"<div style='display:flex;gap:6px;margin-top:8px;'>"
                f"<img src='{pool.random_photo(rng)}' style='width:78px;height:78px;border-radius:6px;object-fit:cover;'/>"
                f"<img src='{pool.random_photo(rng)}' style='width:78px;height:78px;border-radius:6px;object-fit:cover;'/></div>"
            )
        items.append(
            f"<div style='background:{card};padding:13px 15px;margin-bottom:8px;border-bottom:1px solid {border};'>"
            f"<div style='display:flex;align-items:center;gap:9px;'>"
            f"{avatar_tag(av, 32, '50%')}"
            f"<div><div>{uname_tag(n, 'font-size:13px;font-weight:600;')}</div>"
            f"<div style='font-size:11px;color:{sub};'>{rng.choice(TIMES)} · 规格：标准版 黑色</div></div></div>"
            f"<div style='font-size:14px;line-height:1.5;margin-top:8px;'>{html.escape(pick_msg(rng, 'cn'))}</div>"
            f"{pics}</div>"
        )
    header = f"<div style='background:{card};padding:12px 15px;font-size:15px;font-weight:700;border-bottom:1px solid {border};'>宝贝评价 ({rng.randint(200, 9999)}+)</div>"
    return base_page(header + f"<div style='padding-bottom:44px;'>{''.join(items)}</div>", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_pc_web_negatives(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """Hard negative: Wide PC Web pages with category tabs, download/login buttons, and multi-column image cards (0 avatars, 0 usernames!)."""
    dark = rng.random() < 0.5
    bg = "#0c0d10" if dark else "#f7f8fa"
    card = "#181a20" if dark else "#ffffff"
    fg = "#f0f2f5" if dark else "#18191c"
    sub = "#8d93a0" if dark else "#6b7280"
    border = "#282c36" if dark else "#e5e7eb"
    cols = 4 if width < 1300 else 5

    nav = (
        f"<div style='display:flex;align-items:center;justify-content:space-between;padding:14px 24px;background:{card};border-bottom:1px solid {border};'>"
        f"<div style='display:flex;gap:18px;font-size:14px;'>"
        f"<span style='font-weight:700;'>推荐</span><span style='color:{sub};'>数码</span><span style='color:{sub};'>旅行</span>"
        f"<span style='color:{sub};'>美食</span><span style='color:{sub};'>家居</span><span style='color:{sub};'>教程</span></div>"
        f"<div style='display:flex;gap:14px;font-size:13px;color:{sub};'>"
        f"<span>下载客户端</span><span>创作中心</span><span>登录 / 注册</span></div></div>"
    )
    cards = []
    for _ in range(cols * 3):
        cards.append(
            f"<div style='background:{card};border-radius:10px;overflow:hidden;border:1px solid {border};'>"
            f"<img src='{pool.random_photo(rng)}' style='width:100%;height:{rng.choice([150, 185, 220])}px;object-fit:cover;display:block;'/>"
            f"<div style='padding:10px;'>"
            f"<div style='font-size:14px;font-weight:600;line-height:1.35;'>{html.escape(pick_title(rng))}</div>"
            f"<div style='display:flex;justify-content:space-between;font-size:12px;color:{sub};margin-top:8px;'>"
            f"<span>¥{rng.randint(39, 1999)}</span><span>月销 {rng.randint(50, 5000)}+</span></div></div></div>"
        )
    grid = f"<div style='display:grid;grid-template-columns:repeat({cols},1fr);gap:16px;padding:18px 24px;'>{''.join(cards)}</div>"
    return base_page(nav + grid, "", bg, fg, rng.choice(FONTS))


# ---------------------------------------------------------------------------
# Mobile & Classic Archetypes (from v2, upgraded with expanded short-name pool)
# ---------------------------------------------------------------------------

def render_xhs_feed(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#121212" if dark else "#f5f5f5"
    card_bg = "#1e1e1e" if dark else "#ffffff"
    top_bg = "#161616" if dark else "#ffffff"
    fg = "#f0f0f0" if dark else "#222222"
    sub = "#8e8e93" if dark else "#777777"
    border = "#282828" if dark else "#ececec"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=top_bg)

    def make_col(n_cards: int) -> str:
        cards = []
        for _ in range(n_cards):
            name = pick_name(rng, "mix")
            av = pool.sample_avatar(rng, name)
            cover = pool.random_photo(rng)
            img_h = rng.choice([175, 200, 225, 245])
            likes = rng.choice([str(rng.randint(12, 999)), f"{rng.randint(1,9)}.{rng.randint(0,9)}万"])
            av_sz = rng.choice([16, 18, 20])
            cards.append(
                f"<div style='background:{card_bg};border-radius:8px;overflow:hidden;margin-bottom:8px;'>"
                f"<img src='{cover}' style='width:100%;height:{img_h}px;object-fit:cover;display:block;'/>"
                f"<div style='padding:8px 8px 9px;'>"
                f"<div style='font-size:13px;font-weight:600;line-height:1.35;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;'>{html.escape(pick_title(rng))}</div>"
                f"<div style='display:flex;align-items:center;justify-content:space-between;margin-top:7px;gap:6px;'>"
                f"<div style='display:flex;align-items:center;gap:5px;min-width:0;overflow:hidden;'>"
                f"{avatar_tag(av, av_sz, '50%')}"
                f"{uname_tag(name, f'font-size:11px;color:{sub};overflow:hidden;text-overflow:ellipsis;max-width:92px;')}"
                f"</div><span style='font-size:11px;color:{sub};flex-shrink:0;'>♡ {likes}</span>"
                f"</div></div></div>"
            )
        return "".join(cards)

    n_per_col = max(3, height // 240 + 1)
    top_bar = (
        f"<div style='background:{top_bg};border-bottom:1px solid {border};padding:8px 14px 10px;display:flex;align-items:center;justify-content:space-between;'>"
        f"<span style='font-size:16px;color:{sub};'>☰</span>"
        f"<div style='display:flex;gap:18px;font-size:15px;'><span style='color:{sub};'>关注</span>"
        f"<span style='font-weight:700;border-bottom:2px solid #ff2442;padding-bottom:3px;'>发现</span>"
        f"<span style='color:{sub};'>附近</span></div><span style='font-size:15px;color:{sub};'>🔍</span></div>"
    )
    bottom_nav = (
        f"<div style='position:fixed;bottom:{18 if hb else 0}px;left:0;right:0;z-index:20;height:46px;background:{top_bg};border-top:1px solid {border};"
        f"display:flex;align-items:center;justify-content:space-around;font-size:14px;font-weight:600;'>"
        f"<span>首页</span><span style='color:{sub};font-weight:400;'>热门</span>"
        f"<span style='background:#ff2442;color:#fff;padding:3px 13px;border-radius:8px;font-size:16px;'>+</span>"
        f"<span style='color:{sub};font-weight:400;'>消息</span><span style='color:{sub};font-weight:400;'>我</span></div>"
    )
    body = f"{top_bar}<div style='display:flex;gap:8px;padding:8px 8px 80px;align-items:flex-start;'><div style='flex:1;min-width:0;'>{make_col(n_per_col)}</div><div style='flex:1;min-width:0;'>{make_col(n_per_col)}</div></div>{bottom_nav}"
    return base_page(body, "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_xhs_detail(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.3
    bg = "#141416" if dark else "#ffffff"
    fg = "#f2f2f2" if dark else "#222222"
    sub = "#8e8e93" if dark else "#888888"
    border = "#27272a" if dark else "#efefef"
    chip_bg = "#26262a" if dark else "#f5f5f5"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)
    author = pick_name(rng, "mix")
    author_av = pool.sample_avatar(rng, author)
    comments = []
    for i in range(rng.randint(3, 6)):
        c_name = author if i == 1 and rng.random() < 0.4 else pick_name(rng, "mix")
        c_av = author_av if c_name == author else pool.sample_avatar(rng, c_name)
        author_pill = f"<span style='font-size:10px;background:{chip_bg};color:{sub};padding:1px 5px;border-radius:8px;margin-left:5px;'>作者</span>" if c_name == author else ""
        sub_html = ""
        if rng.random() < 0.45:
            r1 = pick_name(rng, "mix")
            rav = pool.sample_avatar(rng, r1)
            sub_html = (
                f"<div style='display:flex;gap:7px;margin-top:8px;'>{avatar_tag(rav, 20, '50%')}"
                f"<div style='flex:1;min-width:0;'><div>{uname_tag(r1, f'font-size:12px;color:{sub};')} <span style='font-size:12px;color:{sub};'>回复</span> {uname_tag(c_name, f'font-size:12px;color:{sub};')}</div>"
                f"<div style='font-size:13px;line-height:1.45;margin-top:2px;'>{html.escape(pick_msg(rng, 'cn'))}</div></div></div>"
            )
        comments.append(
            f"<div style='display:flex;gap:10px;padding:10px 14px;border-bottom:1px solid {border};'>{avatar_tag(c_av, 32, '50%')}"
            f"<div style='flex:1;min-width:0;'><div style='display:flex;align-items:center;'>{uname_tag(c_name, f'font-size:12px;color:{sub};')}{author_pill}</div>"
            f"<div style='font-size:14px;line-height:1.45;margin-top:3px;'>{html.escape(pick_msg(rng, 'cn'))}</div>"
            f"<div style='font-size:11px;color:{sub};margin-top:4px;'>{rng.choice(TIMES)} {rng.choice(LOCATIONS)} · 回复</div>{sub_html}</div></div>"
        )
    comments_only = rng.random() < 0.45
    if comments_only:
        hero_block = ""
    else:
        hero_media = (
            f"<div style='padding:10px;background:{chip_bg};'>{make_promo_table_html(rng, pool, compact=True)}</div>"
            if rng.random() < 0.24
            else f"<img src='{pool.random_photo(rng)}' style='width:100%;height:{rng.choice([210, 250, 290])}px;object-fit:cover;display:block;'/>"
        )
        hero_block = (
            f"{hero_media}"
            f"<div style='padding:12px 14px;border-bottom:1px solid {border};'>"
            f"<div style='font-size:17px;font-weight:700;line-height:1.35;'>{html.escape(pick_title(rng))}</div>"
            f"<div style='font-size:14px;line-height:1.6;margin-top:6px;'>{html.escape(pick_msg(rng, 'cn'))}</div>"
            f"<div style='font-size:11px;color:{sub};margin-top:8px;'>编辑于 {rng.choice(TIMES)} {rng.choice(LOCATIONS)}</div>"
            f"</div>"
            f"<div style='padding:10px 14px 4px;font-size:13px;color:{sub};'>共 {rng.randint(28, 860)} 条评论</div>"
        )
    svg_heart = f"<svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='{fg}' stroke-width='1.9'><path d='M12 20s-7-4.5-9-9a5 5 0 0 1 9-3 5 5 0 0 1 9 3c-2 4.5-9 9-9 9z'/></svg>"
    svg_star = f"<svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='{fg}' stroke-width='1.9'><polygon points='12,2 15,9 22,9.5 16.5,14 18.2,21 12,17.2 5.8,21 7.5,14 2,9.5 9,9'/></svg>"
    svg_chat = f"<svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='{fg}' stroke-width='1.9'><path d='M21 11.5a8.5 8.5 0 0 1-8.5 8.5 8.6 8.6 0 0 1-3.8-.9L3 21l1.9-5.2A8.5 8.5 0 1 1 21 11.5z'/></svg>"
    bottom_bar = (
        f"<div style='position:fixed;bottom:{18 if hb else 0}px;left:0;right:0;z-index:25;height:52px;background:{bg};"
        f"border-top:1px solid {border};display:flex;align-items:center;gap:10px;padding:0 12px;'>"
        f"<div style='flex:1;height:34px;border-radius:17px;background:{chip_bg};display:flex;align-items:center;gap:6px;padding:0 12px;color:{sub};font-size:13px;'>✎ 说点什么...</div>"
        f"<div style='display:flex;align-items:center;gap:12px;font-size:13px;color:{fg};flex-shrink:0;'>"
        f"<span style='display:inline-flex;align-items:center;gap:3px;'>{svg_heart}{rng.randint(20, 999)}</span>"
        f"<span style='display:inline-flex;align-items:center;gap:3px;'>{svg_star}{rng.randint(10, 500)}</span>"
        f"<span style='display:inline-flex;align-items:center;gap:3px;'>{svg_chat}{rng.randint(5, 300)}</span></div></div>"
    )
    body = f"""
    <div style='position:sticky;top:{40 if sb else 0}px;z-index:20;height:48px;background:{bg};border-bottom:1px solid {border};display:flex;align-items:center;justify-content:space-between;padding:0 14px;'>
      <div style='display:flex;align-items:center;gap:10px;'><span style='font-size:20px;'>‹</span>{avatar_tag(author_av, 32, '50%')}{uname_tag(author, 'font-size:14px;font-weight:600;')}</div>
      <div style='display:flex;align-items:center;gap:10px;'><span style='border:1px solid #ff2442;color:#ff2442;font-size:12px;font-weight:600;padding:3px 12px;border-radius:14px;'>关注</span><span style='font-size:16px;'>↗</span></div>
    </div>
    {hero_block}
    <div style='padding-bottom:84px;'>{''.join(comments)}</div>
    {bottom_bar}
    """
    return base_page(body, "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_douyin_video(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=True)
    name = pick_name(rng, "mix")
    handle_text = f"@{name}" if rng.random() < 0.85 else rng.choice(HANDLES)
    av = pool.sample_avatar(rng, name)
    av_size = rng.choice([46, 50, 54])
    nav_h = 52 + (18 if hb else 0)
    body = f"""
    <div style='position:relative;width:100%;height:{height}px;overflow:hidden;background:#000;'>
      <img src='{pool.random_photo(rng)}' style='width:100%;height:100%;object-fit:cover;display:block;filter:brightness(0.84);'/>
      <div style='position:absolute;inset:0;background:linear-gradient(to bottom,rgba(0,0,0,0.38) 0%,rgba(0,0,0,0.02) 25%,rgba(0,0,0,0.05) 58%,rgba(0,0,0,0.72) 100%);'></div>
      <div style='position:absolute;top:{46 if sb else 14}px;left:0;right:0;display:flex;justify-content:center;gap:20px;color:#fff;font-size:15px;'>
        <span style='opacity:0.75;'>关注</span><span style='opacity:0.75;'>同城</span><span style='font-weight:700;border-bottom:2px solid #fff;padding-bottom:4px;'>推荐</span>
      </div>
      <div style='position:absolute;right:10px;bottom:{nav_h + 26}px;display:flex;flex-direction:column;align-items:center;gap:18px;color:#fff;'>
        <div style='position:relative;'>{avatar_tag(av, av_size, '50%', 'border:2px solid #ffffff;')}<div style='position:absolute;bottom:-8px;left:50%;transform:translateX(-50%);width:20px;height:20px;border-radius:50%;background:#fe2c55;color:#fff;font-size:14px;font-weight:700;display:flex;align-items:center;justify-content:center;'>+</div></div>
        <div style='text-align:center;'><div style='font-size:24px;'>♥</div><div style='font-size:11px;'>{rng.randint(1, 35)}.{rng.randint(0,9)}万</div></div>
        <div style='text-align:center;'><div style='font-size:22px;'>💬</div><div style='font-size:11px;'>{rng.randint(120, 9500)}</div></div>
        <div style='text-align:center;'><div style='font-size:22px;'>★</div><div style='font-size:11px;'>{rng.randint(200, 8800)}</div></div>
      </div>
      <div style='position:absolute;left:14px;right:78px;bottom:{nav_h + 18}px;color:#fff;text-shadow:0 1px 4px rgba(0,0,0,0.75);'>
        <div style='margin-bottom:6px;'>{uname_tag(handle_text, 'font-size:16px;font-weight:700;color:#ffffff;')}</div>
        <div style='font-size:13px;line-height:1.45;'>{html.escape(rng.choice(DOUYIN_CAPTIONS))}</div>
      </div>
      <div style='position:fixed;bottom:{18 if hb else 0}px;left:0;right:0;z-index:20;height:52px;background:#000;display:flex;align-items:center;justify-content:space-around;color:rgba(255,255,255,0.65);font-size:14px;font-weight:600;'>
        <span style='color:#fff;'>首页</span><span>朋友</span><span style='background:#fff;color:#000;padding:2px 12px;border-radius:7px;font-size:17px;font-weight:800;'>+</span><span>消息</span><span>我</span>
      </div>
    </div>
    """
    return base_page(body, "", "#000000", "#ffffff", rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_douyin_comments(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.45
    bg = "#161823" if dark else "#ffffff"
    fg = "#f1f1f2" if dark else "#161823"
    sub = "#8a8b91" if dark else "#75777f"
    border = "#262834" if dark else "#f0f0f2"
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=False)
    top_video_h = int(height * rng.uniform(0.24, 0.34))
    items = []
    for i in range(max(4, (height - top_video_h) // 95)):
        n = pick_name(rng, "mix")
        av = pool.sample_avatar(rng, n)
        pill = "<span style='background:#fe2c55;color:#fff;font-size:10px;padding:1px 5px;border-radius:3px;margin-left:5px;'>作者</span>" if i == 0 and rng.random() < 0.6 else ""
        reply_html = ""
        if rng.random() < 0.48:
            r1 = pick_name(rng, "mix")
            rav = pool.sample_avatar(rng, r1)
            reply_html = (
                f"<div style='display:flex;gap:8px;margin-top:8px;'>{avatar_tag(rav, 22, '50%')}"
                f"<div style='flex:1;min-width:0;'><div>{uname_tag(r1, f'font-size:12px;color:{sub};')} <span style='font-size:10px;color:{sub};'>▶</span> {uname_tag(n, f'font-size:12px;color:{sub};')}</div>"
                f"<div style='font-size:13px;line-height:1.4;margin-top:2px;'>{html.escape(pick_msg(rng, 'cn'))}</div></div></div>"
            )
        items.append(
            f"<div style='display:flex;gap:10px;padding:10px 14px;'>{avatar_tag(av, 34, '50%')}"
            f"<div style='flex:1;min-width:0;'><div style='display:flex;align-items:center;'>{uname_tag(n, f'font-size:12px;color:{sub};font-weight:500;')}{pill}</div>"
            f"<div style='font-size:14px;line-height:1.45;margin-top:3px;'>{html.escape(pick_msg(rng, 'cn'))}</div>"
            f"<div style='font-size:11px;color:{sub};margin-top:5px;'>{rng.choice(TIMES)} · {rng.choice(LOCATIONS)}</div>{reply_html}</div></div>"
        )
    body = f"""
    <div style='width:100%;height:{top_video_h}px;overflow:hidden;background:#000;'><img src='{pool.random_photo(rng)}' style='width:100%;height:100%;object-fit:cover;filter:brightness(0.65);'/></div>
    <div style='margin-top:-14px;position:relative;z-index:10;background:{bg};border-radius:14px 14px 0 0;min-height:{height - top_video_h + 20}px;padding-bottom:65px;'>
      <div style='text-align:center;padding:12px 14px 10px;font-size:13px;font-weight:600;border-bottom:1px solid {border};'>{rng.randint(120, 9800)} 条评论</div>
      {''.join(items)}
    </div>
    """
    return base_page(body, "", "#000000", fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_weibo_feed(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#111111" if dark else "#f2f2f5"
    card_bg = "#1c1c1e" if dark else "#ffffff"
    quote_bg = "#252528" if dark else "#f7f7f7"
    fg = "#ececec" if dark else "#222222"
    sub = "#8e8e93" if dark else "#939393"
    border = "#2c2c2e" if dark else "#eeeeee"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=card_bg)
    posts = []
    for _ in range(max(3, height // 240)):
        name = pick_name(rng, "mix")
        av = pool.sample_avatar(rng, name)
        is_vip = rng.random() < 0.65
        v_color = rng.choice(["#ffb502", "#f5493d", "#2c8cf4", ""])
        v_badge = f"<span style='position:absolute;right:-2px;bottom:-1px;width:14px;height:14px;border-radius:50%;background:{v_color};color:#fff;font-size:9px;font-weight:800;display:flex;align-items:center;justify-content:center;border:1.5px solid {card_bg};'>V</span>" if v_color else ""
        name_color = "#f26d1f" if is_vip else fg
        extra = ""
        r_mode = rng.random()
        if r_mode < 0.42:
            orig_name = f"@{pick_name(rng, 'cn')}"
            extra = f"<div style='background:{quote_bg};padding:9px 11px;border-radius:6px;margin-top:8px;font-size:13px;line-height:1.5;'>{uname_tag(orig_name, 'color:#4b7bb5;font-weight:500;')} : {html.escape(pick_msg(rng, 'cn'))}</div>"
        elif r_mode < 0.82:
            cols = rng.choice([2, 3])
            pics = "".join(f"<img src='{pool.random_photo(rng)}' style='width:100%;aspect-ratio:1/1;object-fit:cover;border-radius:4px;display:block;'/>" for _ in range(cols * rng.choice([1, 2])))
            extra = f"<div style='display:grid;grid-template-columns:repeat({cols},1fr);gap:4px;margin-top:8px;max-width:300px;'>{pics}</div>"
        posts.append(
            f"<div style='background:{card_bg};padding:13px 14px 10px;margin-bottom:8px;'>"
            f"<div style='display:flex;align-items:center;justify-content:space-between;'><div style='display:flex;align-items:center;gap:10px;'>"
            f"<div style='position:relative;'>{avatar_tag(av, 40, '50%')}{v_badge}</div>"
            f"<div><div>{uname_tag(name, f'font-size:15px;font-weight:600;color:{name_color};')}</div>"
            f"<div style='font-size:11px;color:{sub};margin-top:2px;'>{rng.choice(TIMES)} 来自 {rng.choice(WEIBO_DEVICES)}</div></div></div>"
            f"<span style='color:#ff8200;border:1px solid #ff8200;font-size:11px;padding:2px 9px;border-radius:12px;'>+ 关注</span></div>"
            f"<div style='font-size:15px;line-height:1.55;margin-top:9px;'>{html.escape(pick_msg(rng, 'cn'))}</div>{extra}"
            f"<div style='display:flex;justify-content:space-around;border-top:1px solid {border};margin-top:10px;padding-top:8px;font-size:12px;color:{sub};'><span>↻ {rng.randint(10,999)}</span><span>💬 {rng.randint(5,600)}</span><span>👍 {rng.randint(30,5000)}</span></div></div>"
        )
    header = f"<div style='background:{card_bg};border-bottom:1px solid {border};height:44px;display:flex;align-items:center;justify-content:space-around;font-size:15px;'><span style='color:{sub};'>关注</span><span style='font-weight:700;border-bottom:2.5px solid #ff8200;padding-bottom:6px;'>推荐</span><span style='color:{sub};'>热搜</span></div>"
    return base_page(header + f"<div style='padding-bottom:44px;'>{''.join(posts)}</div>", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_weibo_comments(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.3
    bg = "#161618" if dark else "#ffffff"
    sub_box = "#222226" if dark else "#f7f7f7"
    fg = "#ececec" if dark else "#222222"
    sub = "#8e8e93" if dark else "#939393"
    border = "#28282c" if dark else "#f0f0f0"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)
    items = []
    for _ in range(max(5, height // 125)):
        n = pick_name(rng, "mix")
        av = pool.sample_avatar(rng, n)
        n_color = rng.choice(["#f26d1f", "#4b7bb5", fg])
        nested = ""
        if rng.random() < 0.55:
            r1 = pick_name(rng, "mix")
            nested = f"<div style='background:{sub_box};padding:7px 9px;border-radius:6px;margin-top:7px;font-size:13px;line-height:1.45;'>{uname_tag(r1, 'color:#4b7bb5;font-weight:500;')} 回复 {uname_tag(f'@{n}', 'color:#4b7bb5;')}: {html.escape(pick_msg(rng, 'cn'))}</div>"
        items.append(
            f"<div style='display:flex;gap:10px;padding:11px 14px;border-bottom:1px solid {border};'>{avatar_tag(av, 34, '50%')}"
            f"<div style='flex:1;min-width:0;'><div>{uname_tag(n, f'font-size:13px;font-weight:600;color:{n_color};')}</div>"
            f"<div style='font-size:14px;line-height:1.5;margin-top:3px;'>{html.escape(pick_msg(rng, 'cn'))}</div>{nested}"
            f"<div style='font-size:11px;color:{sub};margin-top:6px;'>{rng.choice(TIMES)} 来自{rng.choice(LOCATIONS)}</div></div></div>"
        )
    header = f"<div style='padding:11px 14px;border-bottom:1px solid {border};font-size:14px;font-weight:700;'>评论 {rng.randint(80, 4200)}</div>"
    return base_page(header + f"<div style='padding-bottom:44px;'>{''.join(items)}</div>", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_wechat_chat(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    is_group = rng.random() < 0.65
    show_nick = is_group or (rng.random() < 0.35)
    avatar_radius = rng.choice(["4px", "6px", "8px", "50%"])
    av_size = rng.choice([36, 40, 44])
    wallpaper = rng.random() < 0.22
    if wallpaper:
        c1, c2 = rng.choice([("#dbeafe", "#ede9fe"), ("#fce7f3", "#fef3c7"), ("#1e293b", "#0f172a"), ("#ecfdf5", "#e0f2fe")])
        bg = f"linear-gradient(155deg, {c1}, {c2})"
        dark = c1.startswith("#1")
    else:
        bg = "#111111" if dark else "#ededed"
    fg = "#e5e5e5" if dark else "#191919"
    sub = "#8c8c8c" if dark else "#7f7f7f"
    header_bg = "#191919" if dark else "#ededed"
    border = "#262626" if dark else "#dcdcdc"
    bubble_in = "#2c2c2c" if dark else "#ffffff"
    bubble_out = rng.choice(["#2a7e4a", "#1f6feb"]) if dark else rng.choice(["#95ec69", "#a9ea7a", "#cde4ff"])
    bubble_out_fg = "#ffffff" if dark else "#111111"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=header_bg)
    header_title = uname_tag(
        rng.choice(GROUP_TITLES) if is_group else pick_name(rng),
        "font-weight:600;font-size:16px;",
    )
    me_av = pool.sample_avatar(rng, pick_name(rng))
    peers = [(pick_name(rng), "") for _ in range(rng.randint(3, 6))]
    peers = [(n, pool.sample_avatar(rng, n)) for n, _ in peers]
    rows = []
    for i in range(max(6, height // 85)):
        if i == 0 or rng.random() < 0.22:
            rows.append(f"<div style='text-align:center;font-size:11px;color:{sub};margin:10px 0 8px;'>{rng.choice(TIMES)}</div>")
        is_self = rng.random() < 0.32
        is_img = rng.random() < 0.14
        if is_self:
            content = f"<img src='{pool.random_photo(rng)}' style='width:140px;height:100px;object-fit:cover;border-radius:6px;display:block;'/>" if is_img else f"<div style='background:{bubble_out};color:{bubble_out_fg};padding:9px 12px;border-radius:8px;font-size:14px;line-height:1.45;max-width:{int(width*0.64)}px;'>{html.escape(pick_msg(rng))}</div>"
            rows.append(f"<div style='display:flex;justify-content:flex-end;align-items:flex-start;gap:10px;margin:10px 12px;'>{content}{avatar_tag(me_av, av_size, avatar_radius)}</div>")
        else:
            pname, pav = peers[0] if not is_group else rng.choice(peers)
            nick_html = f"<div style='margin-bottom:3px;'>{uname_tag(pname, f'font-size:12px;color:{sub};')}</div>" if show_nick else ""
            content = f"<img src='{pool.random_photo(rng)}' style='width:145px;height:105px;object-fit:cover;border-radius:6px;display:block;'/>" if is_img else f"<div style='background:{bubble_in};color:{fg};padding:9px 12px;border-radius:8px;font-size:14px;line-height:1.45;max-width:{int(width*0.64)}px;'>{html.escape(pick_msg(rng))}</div>"
            rows.append(f"<div style='display:flex;justify-content:flex-start;align-items:flex-start;gap:10px;margin:10px 12px;'>{avatar_tag(pav, av_size, avatar_radius)}<div style='display:flex;flex-direction:column;align-items:flex-start;'>{nick_html}{content}</div></div>")
    body = f"""
    <div style='position:sticky;top:{40 if sb else 0}px;z-index:10;height:46px;background:{header_bg};border-bottom:1px solid {border};display:flex;align-items:center;justify-content:space-between;padding:0 14px;'>
      <span style='font-size:18px;'>‹</span><div>{header_title}</div><span style='font-size:18px;letter-spacing:2px;'>···</span>
    </div>
    <div style='padding:6px 0 84px;'>{"".join(rows)}</div>
    <div style='position:fixed;bottom:{18 if hb else 0}px;left:0;right:0;z-index:10;height:48px;background:{header_bg};border-top:1px solid {border};display:flex;align-items:center;gap:10px;padding:0 12px;'>
      <div style='flex:1;height:34px;border-radius:6px;background:{bubble_in};'></div><span style='font-size:13px;color:{sub};'>发送</span>
    </div>
    """
    return base_page(body, "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_comment_section(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#141416" if dark else "#ffffff"
    fg = "#f0f0f0" if dark else "#222222"
    sub = "#8e8e93" if dark else "#888888"
    card_bg = "#1e1e22" if dark else "#f7f8fa"
    border = "#28282c" if dark else "#efefef"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)
    items = []
    for _ in range(max(5, height // 135)):
        name = pick_name(rng)
        av = pool.sample_avatar(rng, name)
        sub_replies = []
        for _ in range(rng.randint(0, 2)):
            r1, r2 = pick_name(rng), pick_name(rng)
            rav = pool.sample_avatar(rng, r1)
            head = f"{uname_tag(r1, f'font-size:12px;color:{sub};font-weight:500;')} <span style='font-size:12px;color:{sub};'>回复</span> {uname_tag(r2, f'font-size:12px;color:{sub};font-weight:500;')}" if rng.random() < 0.5 else uname_tag(r1, f"font-size:12px;color:{sub};font-weight:500;")
            sub_replies.append(f"<div style='display:flex;gap:8px;margin-top:8px;padding:8px 10px;background:{card_bg};border-radius:8px;'>{avatar_tag(rav, 22, '50%')}<div style='flex:1;min-width:0;'><div>{head}</div><div style='font-size:13px;line-height:1.45;margin-top:3px;'>{html.escape(pick_msg(rng))}</div></div></div>")
        items.append(f"<div style='display:flex;gap:10px;padding:12px 14px;border-bottom:1px solid {border};'>{avatar_tag(av, 34, '50%')}<div style='flex:1;min-width:0;'><div>{uname_tag(name, f'font-size:13px;color:{sub};font-weight:500;')}</div><div style='font-size:14px;line-height:1.5;margin-top:4px;'>{html.escape(pick_msg(rng))}</div>{''.join(sub_replies)}</div></div>")
    return base_page(f"<div style='padding:12px 14px;border-bottom:1px solid {border};font-size:14px;font-weight:600;'>共 {rng.randint(42, 2380)} 条评论</div><div style='padding-bottom:44px;'>{''.join(items)}</div>", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_social_feed(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """X / Twitter mobile feed & reply threads: circular + square brand avatars, thread lines, blue '+' FAB, reply bar."""
    dark = rng.random() < 0.35
    bg = "#000000" if dark else "#ffffff"
    fg = "#e7e9ea" if dark else "#0f1419"
    sub = "#71767b" if dark else "#536471"
    border = "#2f3336" if dark else "#eff3f4"
    pill_bg = "#16181c" if dark else "#f3f4f6"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)

    is_thread = rng.random() < 0.45
    show_top_tabs = (not is_thread) and rng.random() < 0.65
    top_html = ""
    if show_top_tabs:
        self_av = pool.make_svg_avatar(rng, "U") if rng.random() < 0.45 else pool.sample_avatar(rng, "U")
        top_html = (
            f"<div style='background:{bg};border-bottom:1px solid {border};'>"
            f"<div style='display:flex;align-items:center;justify-content:space-between;padding:8px 14px;'>"
            f"{avatar_tag(self_av, 30, '50%')}<span style='font-size:20px;font-weight:900;'>𝕏</span><span style='font-size:16px;color:{sub};'>👤+</span></div>"
            f"<div style='display:flex;justify-content:space-around;font-size:14px;padding:6px 0 8px;'>"
            f"<span style='color:{sub};'>Following</span><span style='font-weight:700;border-bottom:3px solid #1d9bf0;padding-bottom:6px;'>Science</span>"
            f"<span style='color:{sub};'>Tech</span></div></div>"
        )

    cards = []
    n_cards = max(4, height // 155)
    for idx in range(n_cards):
        name = pick_name(rng)
        handle = rng.choice(HANDLES)
        is_brand = rng.random() < 0.24
        av = make_brand_square_avatar(rng) if is_brand else pool.sample_avatar(rng, name)
        av_rad = "8px" if is_brand else "50%"
        verified = "<span style='color:#1d9bf0;font-size:12px;'>✔</span>" if rng.random() < 0.45 else ""
        handle_html = f" {uname_tag(handle, f'font-size:13px;color:{sub};')}" if rng.random() < 0.78 else ""
        if not is_thread and rng.random() < 0.42:
            media = (
                f"<div style='margin-top:8px;'>{make_promo_table_html(rng, pool, compact=True)}</div>"
                if rng.random() < 0.24
                else f"<img src='{pool.random_photo(rng)}' style='width:100%;height:155px;object-fit:cover;border-radius:12px;margin-top:8px;display:block;'/>"
            )
        else:
            media = ""
        thread_line = (
            f"<div style='width:2px;flex:1;background:{border};margin:4px auto 0;min-height:18px;'></div>"
            if (is_thread and idx < n_cards - 1)
            else ""
        )
        actions = (
            f"<div style='display:flex;justify-content:space-between;color:{sub};font-size:12px;margin-top:8px;padding-right:16px;'>"
            f"<span>💬 {rng.randint(1,90)}</span><span>🔁 {rng.randint(0,40)}</span><span>♡ {rng.randint(2,500)}</span>"
            f"<span>📊 {rng.randint(1,40)}K</span><span>🔖</span></div>"
        )
        cards.append(
            f"<div style='display:flex;gap:10px;padding:11px 14px;border-bottom:1px solid {border};'>"
            f"<div style='display:flex;flex-direction:column;align-items:center;'>{avatar_tag(av, 40, av_rad)}{thread_line}</div>"
            f"<div style='flex:1;min-width:0;'>"
            f"<div style='display:flex;align-items:center;justify-content:space-between;gap:4px;'>"
            f"<div style='display:flex;align-items:baseline;flex-wrap:wrap;gap:4px;min-width:0;'>"
            f"{uname_tag(name, 'font-size:14px;font-weight:700;')}{verified}{handle_html}"
            f"<span style='font-size:12px;color:{sub};'>· {rng.choice(['49m','2h','3h','9h','1d'])}</span></div>"
            f"<span style='color:{sub};font-size:13px;flex-shrink:0;'>⊘ ⋮</span></div>"
            f"<div style='font-size:14px;line-height:1.48;margin-top:4px;'>{html.escape(pick_msg(rng))}</div>"
            f"{media}{actions}</div></div>"
        )

    bottom_extra = ""
    if is_thread:
        me_av = pool.sample_avatar(rng, "me")
        bottom_extra = (
            f"<div style='position:fixed;bottom:{64 if hb else 46}px;left:10px;right:10px;z-index:22;height:44px;"
            f"background:{pill_bg};border:1px solid {border};border-radius:22px;display:flex;align-items:center;gap:10px;padding:0 12px;'>"
            f"{avatar_tag(me_av, 26, '50%')}<span style='flex:1;font-size:13px;color:{sub};'>Post your reply</span>"
            f"<span style='color:{sub};font-size:14px;'>🖼 GIF</span></div>"
        )
    else:
        # Classic X blue circular '+' FAB (hard negative against circular avatars!)
        bottom_extra = (
            f"<div style='position:fixed;right:16px;bottom:{74 if hb else 56}px;z-index:25;width:52px;height:52px;"
            f"border-radius:50%;background:#1d9bf0;color:#fff;font-size:28px;font-weight:400;display:flex;align-items:center;"
            f"justify-content:center;box-shadow:0 4px 12px rgba(29,155,240,0.4);'>+</div>"
        )
    bottom_nav = (
        f"<div style='position:fixed;bottom:{18 if hb else 0}px;left:0;right:0;z-index:20;height:46px;background:{bg};"
        f"border-top:1px solid {border};display:flex;align-items:center;justify-content:space-around;font-size:18px;color:{fg};'>"
        f"<span>⌂</span><span>🔍</span><span>⊘</span><span>🔔</span><span>✉</span></div>"
    )
    return base_page(f"{top_html}<div style='padding-bottom:112px;'>{''.join(cards)}</div>{bottom_extra}{bottom_nav}", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_wechat_channels_comments(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """微信视频号评论区：顶部视频 + 评论行把「昵称 + IP属地 + 日期」排在同一行 + 底部带自己头像和占位文的输入框."""
    dark = rng.random() < 0.25
    bg = "#141416" if dark else "#ffffff"
    fg = "#f0f0f0" if dark else "#191919"
    sub = "#8e8e93" if dark else "#8c8c8c"
    border = "#28282c" if dark else "#f0f0f0"
    pill_bg = "#26262a" if dark else "#f4f5f7"
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=False)
    top_h = int(height * rng.uniform(0.20, 0.28))

    dates = ["10月11日", "9月14日", "3天前", "昨天", "2小时前", "11月2日"]
    items = []
    for _ in range(max(4, (height - top_h) // 105)):
        n = pick_name(rng, "mix")
        av = pool.sample_avatar(rng, n)
        loc = rng.choice(LOCATIONS)
        dt = rng.choice(dates)
        nested = ""
        if rng.random() < 0.55:
            rn = pick_name(rng, "mix")
            rav = pool.sample_avatar(rng, rn)
            nested = (
                f"<div style='display:flex;gap:8px;margin-top:9px;'>{avatar_tag(rav, 22, '50%')}"
                f"<div style='flex:1;min-width:0;'>"
                f"<div style='display:flex;align-items:baseline;gap:6px;flex-wrap:wrap;'>"
                f"{uname_tag(rn, f'font-size:12px;color:{sub};')}"
                f"<span style='font-size:11px;color:{sub};'>{rng.choice(LOCATIONS)} {rng.choice(dates)}</span></div>"
                f"<div style='font-size:13px;line-height:1.45;margin-top:3px;'>{html.escape(pick_msg(rng, 'cn'))}</div></div></div>"
            )
        items.append(
            f"<div style='display:flex;gap:10px;padding:11px 14px;border-bottom:1px solid {border};'>{avatar_tag(av, 34, '50%')}"
            f"<div style='flex:1;min-width:0;'>"
            f"<div style='display:flex;align-items:center;justify-content:space-between;'>"
            f"<div style='display:flex;align-items:baseline;gap:6px;flex-wrap:wrap;'>"
            f"{uname_tag(n, f'font-size:13px;color:{sub};font-weight:500;')}"
            f"<span style='font-size:11px;color:{sub};'>{loc} {dt}</span></div>"
            f"<span style='font-size:12px;color:{sub};'>{rng.randint(1,45)} 👍</span></div>"
            f"<div style='font-size:14px;line-height:1.48;margin-top:4px;'>{html.escape(pick_msg(rng, 'cn'))}</div>"
            f"{nested}</div></div>"
        )

    me_av = pool.sample_avatar(rng, "me")
    bottom_bar = (
        f"<div style='position:fixed;bottom:{18 if hb else 0}px;left:0;right:0;z-index:25;height:52px;background:{bg};"
        f"border-top:1px solid {border};display:flex;align-items:center;gap:10px;padding:0 12px;'>"
        f"{avatar_tag(me_av, 30, '50%')}"
        f"<div style='flex:1;height:34px;border-radius:17px;background:{pill_bg};display:flex;align-items:center;justify-content:space-between;padding:0 12px;color:{sub};font-size:13px;'>"
        f"<span>善语结善缘，恶言伤人心</span><span>🎤</span></div>"
        f"<span style='font-size:18px;color:{fg};'>☺ 🖼</span></div>"
    )
    body = f"""
    <div style='width:100%;height:{top_h}px;overflow:hidden;background:#000;'><img src='{pool.random_photo(rng)}' style='width:100%;height:100%;object-fit:cover;filter:brightness(0.75);'/></div>
    <div style='margin-top:-12px;position:relative;z-index:10;background:{bg};border-radius:14px 14px 0 0;min-height:{height - top_h + 20}px;padding-bottom:78px;'>
      <div style='display:flex;align-items:center;justify-content:space-between;padding:12px 14px;border-bottom:1px solid {border};'>
        <span style='font-size:14px;font-weight:600;'>评论 {rng.randint(10, 480)}</span>
        <span style='font-size:12px;color:#576b95;'>🔍 都在搜: 自动化设备</span>
      </div>
      {''.join(items)}
    </div>
    {bottom_bar}
    """
    return base_page(body, "", "#000000", fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


BRAND_PRODUCT_ITEMS = [
    ("超级影视", "年卡", 49), ("视频会员", "活动大促", 68), ("高清影院", "年卡", 78),
    ("芒果季卡", "年卡", 49), ("全网影视", "年卡", 58), ("音乐黑胶", "年卡", 58),
    ("电商Plus", "年卡", 12), ("云盘SVIP", "限时特惠", 88), ("听书畅听", "季卡", 39),
    ("剪辑会员", "年卡", 66), ("网盘扩容", "月卡", 19), ("动漫大会员", "年卡", 72),
    ("体育通票", "赛季卡", 98), ("读书会员", "年卡", 45), ("办公套装Pro", "官方直充", 89),
    ("出行尊享", "季卡", 29), ("咖啡通兑", "活动大促", 36), ("学习会员", "年卡", 59),
]

MINI_APP_LABELS = [
    ("极光", "视频"), ("云听", "音乐"), ("轻剪", "会员"), ("快盘", "网盘"),
    ("畅读", "听书"), ("星图", "修图"), ("鲸鱼", "笔记"), ("风行", "影视"),
    ("云闪", "工具"), ("智算", "助手"), ("酷听", "电台"), ("飞速", "网测"),
]


def make_app_logo_html(rng: random.Random, pool: AvatarPool, size: int = 38, radius: int = 10) -> str:
    """Realistic non-avatar rounded-square App/Brand icon (NO data-mask!).
    Covers white-bg vector emblems, vibrant gradients, wordmarks, dark icons, and mascot thumbnails."""
    style = rng.randint(0, 4)
    c1, c2 = rng.choice([
        ("#22c55e", "#16a34a"), ("#f97316", "#facc15"), ("#ef4444", "#dc2626"),
        ("#3b82f6", "#2563eb"), ("#8b5cf6", "#ec4899"), ("#06b6d4", "#2563eb"),
        ("#14b8a6", "#6366f1"), ("#e11d48", "#fb7185"), ("#111827", "#374151"),
    ])
    if style == 0:
        # White rounded-square with colorful SVG emblem (like Tencent Video / Youku / Quark / DeepSeek)
        shape = rng.choice([
            f"<polygon points='11,8 27,18 11,28' fill='{c1}'/><circle cx='18' cy='18' r='5' fill='{c2}' opacity='0.85'/>",
            f"<circle cx='18' cy='18' r='11' fill='none' stroke='{c1}' stroke-width='4.5'/><circle cx='21' cy='15' r='4' fill='{c2}'/>",
            f"<rect x='7' y='10' width='22' height='16' rx='5' fill='{c1}'/><polygon points='16,14 23,18 16,22' fill='#fff'/>",
            f"<path d='M7 22 Q13 9 18 18 T29 14' fill='none' stroke='{c1}' stroke-width='4.2' stroke-linecap='round'/>",
            f"<polygon points='18,6 29,18 18,30 7,18' fill='{c1}'/><circle cx='18' cy='18' r='4' fill='#fff'/>",
        ])
        return (
            f"<div style='width:{size}px;height:{size}px;border-radius:{radius}px;background:#ffffff;"
            f"box-shadow:0 2px 5px rgba(0,0,0,0.18);display:flex;align-items:center;justify-content:center;flex-shrink:0;overflow:hidden;'>"
            f"<svg width='{int(size*0.82)}' height='{int(size*0.82)}' viewBox='0 0 36 36'>{shape}</svg></div>"
        )
    if style == 1:
        # Vibrant gradient rounded-square with white/tinted abstract glyph (like MangoTV / NetEase / Ximalaya)
        glyph = rng.choice([
            "<path d='M10 25 C10 13 18 10 24 14 C28 17 25 25 18 25 C14 25 14 19 18 18' fill='none' stroke='#fff' stroke-width='3.5' stroke-linecap='round'/>",
            "<polygon points='13,10 26,18 13,26' fill='#fff'/>",
            "<circle cx='18' cy='18' r='9' fill='none' stroke='#fff' stroke-width='3.5'/><circle cx='18' cy='18' r='3' fill='#fff'/>",
            "<path d='M9 14 L18 9 L27 14 L27 23 L18 28 L9 23 Z' fill='none' stroke='#fff' stroke-width='3'/>",
        ])
        return (
            f"<div style='width:{size}px;height:{size}px;border-radius:{radius}px;background:linear-gradient(135deg,{c1},{c2});"
            f"box-shadow:0 2px 5px rgba(0,0,0,0.2);display:flex;align-items:center;justify-content:center;flex-shrink:0;overflow:hidden;'>"
            f"<svg width='{int(size*0.8)}' height='{int(size*0.8)}' viewBox='0 0 36 36'>{glyph}</svg></div>"
        )
    if style == 2:
        # Colorful rounded-square with short wordmark (like iQIYI / Bilibili / VIP / Kimi)
        txt = rng.choice(["VIP", "HD", "TV", "PRO", "PLUS", "听", "影", "乐", "AI", "K"])
        fs = max(10, int(size * (0.34 if len(txt) <= 2 else 0.25)))
        return (
            f"<div style='width:{size}px;height:{size}px;border-radius:{radius}px;background:linear-gradient(145deg,{c1},{c2});"
            f"color:#fff;font-size:{fs}px;font-weight:900;letter-spacing:-0.5px;box-shadow:0 2px 5px rgba(0,0,0,0.2);"
            f"display:flex;align-items:center;justify-content:center;flex-shrink:0;'>{txt}</div>"
        )
    if style == 3:
        # White rounded-square with multi-color brand emblem/ribbon SVG (pure vector app logo — NO human faces!)
        badge_svg = rng.choice([
            f"<rect x='4' y='6' width='28' height='24' rx='7' fill='{c1}' opacity='0.14'/><circle cx='14' cy='16' r='6' fill='{c1}'/><circle cx='22' cy='20' r='6' fill='{c2}' opacity='0.9'/>",
            f"<path d='M8 24 L14 10 L20 20 L25 13 L29 24 Z' fill='{c1}'/><circle cx='24' cy='10' r='3.5' fill='{c2}'/>",
            f"<rect x='7' y='7' width='10' height='10' rx='3' fill='{c1}'/><rect x='19' y='7' width='10' height='10' rx='3' fill='{c2}'/><rect x='7' y='19' width='22' height='10' rx='3' fill='{c1}' opacity='0.75'/>",
            f"<path d='M18 6 C25 6 30 11 30 18 C30 25 25 30 18 30 C11 30 6 25 6 18 Z' fill='{c1}' opacity='0.2'/><path d='M11 21 C14 12 22 12 25 21' fill='none' stroke='{c1}' stroke-width='4' stroke-linecap='round'/><circle cx='18' cy='23' r='3' fill='{c2}'/>",
        ])
        return (
            f"<div style='width:{size}px;height:{size}px;border-radius:{radius}px;background:#ffffff;"
            f"box-shadow:0 2px 5px rgba(0,0,0,0.18);display:flex;align-items:center;justify-content:center;flex-shrink:0;overflow:hidden;'>"
            f"<svg width='{int(size*0.86)}' height='{int(size*0.86)}' viewBox='0 0 36 36'>{badge_svg}</svg></div>"
        )
    # Dark sleek app icon with crisp geometric accent
    return (
        f"<div style='width:{size}px;height:{size}px;border-radius:{radius}px;background:#111827;"
        f"box-shadow:0 2px 5px rgba(0,0,0,0.25);display:flex;align-items:center;justify-content:center;flex-shrink:0;'>"
        f"<svg width='{int(size*0.72)}' height='{int(size*0.72)}' viewBox='0 0 36 36'>"
        f"<path d='M8 10 L28 26 M28 10 L8 26' stroke='{c1}' stroke-width='4' stroke-linecap='round'/></svg></div>"
    )


def make_promo_table_html(rng: random.Random, pool: AvatarPool, compact: bool = False) -> str:
    """Vertical [Rounded-Square App/Product Icon] + [Product Name] + [Badge Pill] + [¥Price] promo poster/table (NO data-mask!)."""
    theme = rng.choice([
        ("linear-gradient(155deg,#6f7bf7,#8993fa)", "rgba(255,255,255,0.22)", "#ffffff", "0 1px 3px rgba(0,0,0,0.48)", "linear-gradient(90deg,#f6d365,#e7bc64)", "#1f1f1f"),
        ("linear-gradient(155deg,#2563eb,#4f46e5)", "rgba(255,255,255,0.2)", "#ffffff", "0 1px 3px rgba(0,0,0,0.45)", "linear-gradient(90deg,#fde047,#f59e0b)", "#1f1f1f"),
        ("linear-gradient(155deg,#be123c,#e11d48)", "rgba(255,255,255,0.22)", "#ffffff", "0 1px 3px rgba(0,0,0,0.4)", "#fef08a", "#991b1b"),
        ("#ffffff", "#e5e7eb", "#111827", "none", "#fef3c7", "#92400e"),
        ("#18181b", "#2e2e35", "#f4f4f5", "none", "#f59e0b", "#111827"),
    ])
    card_bg, border_col, title_col, txt_shadow, pill_bg, pill_fg = theme
    n_rows = rng.randint(3, 5) if compact else rng.randint(5, 7)
    chosen = rng.sample(BRAND_PRODUCT_ITEMS, k=n_rows)
    ico_sz = 34 if compact else rng.choice([36, 40, 44])
    rows = []
    for title, tag, base_price in chosen:
        price = max(9, base_price + rng.randint(-6, 12))
        fire = "🔥" if rng.random() < 0.7 else ""
        price_col = "#fde047" if title_col == "#ffffff" else "#ef4444"
        rows.append(
            f"<div style='display:flex;align-items:center;gap:8px;padding:{4 if compact else 5}px 4px;'>"
            f"{make_app_logo_html(rng, pool, size=ico_sz, radius=9)}"
            f"<span style='flex:1;min-width:0;font-size:{13 if compact else 15}px;font-weight:800;color:{title_col};"
            f"text-shadow:{txt_shadow};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'>{title}</span>"
            f"<span style='background:{pill_bg};color:{pill_fg};font-size:{10 if compact else 11}px;font-weight:800;"
            f"padding:3px 9px;border-radius:4px;border:1px solid rgba(0,0,0,0.18);flex-shrink:0;'>{tag}</span>"
            f"<span style='font-size:{15 if compact else 17}px;font-weight:900;color:{price_col};text-shadow:{txt_shadow};"
            f"min-width:48px;text-align:right;flex-shrink:0;'>¥{price}{fire}</span></div>"
        )
    bottom_strip = ""
    if not compact and rng.random() < 0.75:
        minis = rng.sample(MINI_APP_LABELS, k=4)
        mini_html = "".join(
            f"<div style='display:flex;align-items:center;gap:4px;'>{make_app_logo_html(rng, pool, size=26, radius=6)}"
            f"<div style='font-size:10px;line-height:1.15;color:{title_col};text-shadow:{txt_shadow};font-weight:700;'>{a}<br/>{b}</div></div>"
            for a, b in minis
        )
        bottom_strip = (
            f"<div style='display:flex;justify-content:space-between;align-items:center;border-top:1px solid {border_col};"
            f"margin-top:6px;padding-top:7px;'>{mini_html}</div>"
            f"<div style='text-align:center;font-size:10px;color:{title_col};opacity:0.9;margin-top:5px;text-shadow:{txt_shadow};'>"
            f"正品直充 | 不自动扣费 | 一次到账 | 官方通道</div>"
        )
    return (
        f"<div style='background:{card_bg};border:1px solid {border_col};border-radius:10px;padding:{8 if compact else 10}px;"
        f"box-shadow:0 6px 20px rgba(0,0,0,0.22);'>{''.join(rows)}{bottom_strip}</div>"
    )


def render_wechat_channels_player(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """微信视频号全屏播放页：左下角头像 + 单行或两行折行长企业/作者名 + 纯黑底栏 + 右下角点赞转发评论计数."""
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=True)
    name = rng.choice(COMPANY_AUTHORS) if rng.random() < 0.78 else pick_name(rng, "cn")
    av = pool.sample_avatar(rng, name)
    nav_h = 22 if hb else 4
    footer_h = 74 + nav_h
    body = f"""
    <div style='position:relative;width:100%;height:{height}px;overflow:hidden;background:#000;'>
      <div style='position:relative;width:100%;height:{height - footer_h}px;overflow:hidden;'>
        <img src='{pool.random_photo(rng)}' style='width:100%;height:100%;object-fit:cover;display:block;filter:brightness(0.86);'/>
        <div style='position:absolute;inset:0;background:linear-gradient(to bottom,rgba(0,0,0,0.38) 0%,transparent 22%,transparent 65%,rgba(0,0,0,0.78) 100%);'></div>
        <div style='position:absolute;top:{46 if sb else 14}px;left:14px;right:14px;display:flex;justify-content:space-between;align-items:center;color:#fff;font-size:15px;'>
          <span>‹</span><div style='display:flex;gap:18px;'><span style='opacity:0.7;'>关注</span><span style='opacity:0.7;'>朋友</span><span style='font-weight:700;border-bottom:2px solid #fff;padding-bottom:3px;'>推荐</span></div><span>🔍 👤</span>
        </div>
        <div style='position:absolute;left:14px;right:14px;bottom:10px;color:#fff;font-size:13px;line-height:1.45;text-shadow:0 1px 3px rgba(0,0,0,0.75);'>
          {html.escape(rng.choice(DOUYIN_CAPTIONS))}
        </div>
      </div>
      <div style='position:absolute;left:0;right:0;bottom:0;height:{footer_h}px;background:#000;padding:8px 14px {nav_h}px;display:flex;align-items:center;justify-content:space-between;gap:10px;'>
        <div style='display:flex;align-items:center;gap:10px;min-width:0;max-width:52%;'>
          {avatar_tag(av, 42, '50%', 'border:1.5px solid rgba(255,255,255,0.55);')}
          <div style='min-width:0;line-height:1.3;'>
            {uname_wrap_tag(name, 'font-size:13px;font-weight:600;color:#ffffff;')}
            <div style='color:#1d9bf0;font-size:11px;margin-top:2px;'>✔</div>
          </div>
        </div>
        <div style='display:flex;align-items:center;gap:14px;color:#fff;font-size:11px;text-align:center;flex-shrink:0;'>
          <div><div style='font-size:18px;'>👍</div>{rng.randint(50,999)}</div>
          <div><div style='font-size:18px;'>↗</div>{rng.randint(10,1800)}</div>
          <div><div style='font-size:18px;'>♡</div>{rng.randint(20,900)}</div>
          <div><div style='font-size:18px;'>💬</div>{rng.randint(5,300)}</div>
        </div>
      </div>
    </div>
    """
    return base_page(body, "", "#000000", "#ffffff", rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_livestream_room(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """小红书/抖音直播间：左上角主播胶囊 + 右上角重叠观众头像 + 居中真实促销价目海报(硬负样本) + 左下角弹幕昵称 + 底部操作栏."""
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=True)
    host = pick_name(rng, "mix")
    host_av = pool.sample_avatar(rng, host)
    viewers = "".join(
        avatar_tag(pool.sample_avatar(rng, pick_name(rng)), 28, "50%", "border:1.5px solid #fff;margin-left:-6px;")
        for _ in range(3)
    )
    danmaku = []
    for i in range(rng.randint(2, 4)):
        dn = pick_name(rng, "cn")
        badge = "<span style='background:#ff2442;color:#fff;font-size:10px;padding:1px 4px;border-radius:4px;margin-right:4px;'>主播</span>" if i == 1 else ""
        danmaku.append(
            f"<div style='background:rgba(0,0,0,0.44);color:#fff;padding:5px 9px;border-radius:10px;font-size:12px;line-height:1.4;margin-bottom:5px;max-width:72%;'>"
            f"{badge}{uname_tag(dn, 'color:#bfdbfe;font-weight:600;')}<span>: {html.escape(pick_msg(rng, 'cn')[:18])}</span></div>"
        )
    poster = (
        f"<div style='position:absolute;top:{112 if sb else 78}px;left:18px;right:18px;'>"
        f"{make_promo_table_html(rng, pool, compact=False)}</div>"
        if rng.random() < 0.85
        else ""
    )
    nav_h = 20 if hb else 4
    float_card = (
        f"<div style='position:absolute;right:12px;bottom:{nav_h + 62}px;width:112px;background:#fff;border-radius:10px;padding:6px;color:#111;box-shadow:0 4px 12px rgba(0,0,0,0.35);'>"
        f"<div style='height:54px;border-radius:6px;background:#18181b;color:#fde047;font-size:11px;font-weight:800;display:flex;align-items:center;justify-content:center;'>PLUS 年卡</div>"
        f"<div style='font-size:11px;font-weight:700;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'>会员年卡直充</div>"
        f"<div style='display:flex;justify-content:space-between;align-items:center;margin-top:3px;'>"
        f"<span style='color:#ef4444;font-size:12px;font-weight:800;'>¥12.9</span>"
        f"<span style='background:#ef4444;color:#fff;font-size:10px;padding:1px 6px;border-radius:8px;'>购买</span></div></div>"
        if rng.random() < 0.65
        else ""
    )
    bg_grad = rng.choice([
        "linear-gradient(155deg,#5a66df,#7681f0)",
        "linear-gradient(155deg,#3b4cca,#5b5fe6)",
        "linear-gradient(155deg,#1e293b,#334155)",
        "linear-gradient(155deg,#7c2d12,#c2410c)",
    ])
    body = f"""
    <div style='position:relative;width:100%;height:{height}px;overflow:hidden;background:{bg_grad};'>
      <img src='{pool.random_photo(rng)}' style='width:100%;height:100%;object-fit:cover;opacity:0.28;'/>
      <div style='position:absolute;top:{48 if sb else 14}px;left:12px;right:12px;display:flex;align-items:center;justify-content:space-between;'>
        <div style='display:flex;align-items:center;gap:7px;background:rgba(0,0,0,0.38);padding:3px 8px 3px 4px;border-radius:20px;'>
          {avatar_tag(host_av, 32, '50%')}
          <div style='line-height:1.2;'>{uname_tag(host, 'font-size:12px;font-weight:600;color:#fff;')}<div style='font-size:10px;color:rgba(255,255,255,0.75);'>{rng.randint(80,999)}赞</div></div>
          <span style='background:#ff2442;color:#fff;font-size:11px;font-weight:600;padding:3px 9px;border-radius:12px;'>关注</span>
        </div>
        <div style='display:flex;align-items:center;'>{viewers}<span style='background:rgba(0,0,0,0.38);color:#fff;font-size:10px;padding:2px 6px;border-radius:10px;margin-left:4px;'>{rng.randint(12,99)}</span></div>
      </div>
      {poster}
      {float_card}
      <div style='position:absolute;left:12px;right:{132 if float_card else 12}px;bottom:{nav_h + 56}px;'>{''.join(danmaku)}</div>
      <div style='position:absolute;left:12px;right:12px;bottom:{nav_h + 8}px;display:flex;align-items:center;gap:8px;'>
        <div style='flex:1;height:36px;border-radius:18px;background:rgba(0,0,0,0.42);color:rgba(255,255,255,0.8);font-size:13px;display:flex;align-items:center;padding:0 14px;'>说点什么...</div>
        <div style='width:36px;height:36px;border-radius:50%;background:rgba(0,0,0,0.42);color:#fff;display:flex;align-items:center;justify-content:center;'>🛒</div>
        <div style='width:36px;height:36px;border-radius:50%;background:rgba(0,0,0,0.42);color:#fff;display:flex;align-items:center;justify-content:center;'>🎁</div>
        <div style='width:36px;height:36px;border-radius:50%;background:rgba(0,0,0,0.42);color:#fff;display:flex;align-items:center;justify-content:center;'>↗</div>
      </div>
    </div>
    """
    return base_page(body, "", "#111", "#fff", rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_discord_slack(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.72
    is_slack = rng.random() < 0.4
    bg = "#313338" if (dark and not is_slack) else ("#1a1d21" if dark else "#ffffff")
    sidebar_bg = "#2b2d31" if (dark and not is_slack) else ("#19171d" if dark else "#f8f8f8")
    fg = "#dbdee1" if dark else "#1d1c1d"
    sub = "#949ba4" if dark else "#616061"
    border = "#3f4147" if dark else "#e5e5e5"
    av_radius = "6px" if is_slack else "50%"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)
    msgs = []
    for _ in range(max(6, height // 78)):
        name = pick_name(rng)
        av = pool.sample_avatar(rng, name)
        nc = rng.choice(ROLE_COLORS_DARK if dark else ROLE_COLORS_LIGHT)
        msgs.append(f"<div style='display:flex;gap:12px;padding:8px 16px;'>{avatar_tag(av, 38, av_radius)}<div style='flex:1;min-width:0;'><div style='display:flex;align-items:baseline;gap:8px;'>{uname_tag(name, f'font-size:14px;font-weight:600;color:{nc};')}<span style='font-size:11px;color:{sub};'>{rng.choice(TIMES)}</span></div><div style='font-size:14px;line-height:1.45;margin-top:2px;'>{html.escape(pick_msg(rng))}</div></div></div>")
    sidebar = f"<div style='width:200px;background:{sidebar_bg};border-right:1px solid {border};padding:12px 8px;flex-shrink:0;font-size:13px;color:{sub};'># general<br/><br/># engineering<br/><br/># releases</div>" if width >= 720 else ""
    body = f"<div style='display:flex;min-height:{height}px;'>{sidebar}<div style='flex:1;min-width:0;'><div style='height:46px;border-bottom:1px solid {border};display:flex;align-items:center;padding:0 16px;font-weight:700;'># engineering</div><div style='padding:8px 0 44px;'>{''.join(msgs)}</div></div></div>"
    return base_page(body, "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_contact_list(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#121212" if dark else "#ffffff"
    fg = "#f2f2f2" if dark else "#1a1a1a"
    sub = "#888888" if dark else "#8c8c8c"
    border = "#242424" if dark else "#f0f0f0"
    av_radius = rng.choice(["50%", "6px", "10px"])
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)
    rows = []
    for _ in range(max(8, height // 66)):
        is_grp = rng.random() < 0.30
        name = rng.choice(GROUP_TITLES) if is_grp else pick_name(rng)
        av_html = (
            group_avatar_tag(rng, pool, 44, av_radius, dark)
            if is_grp
            else avatar_tag(pool.sample_avatar(rng, name), 44, av_radius)
        )
        name_html = (
            wecom_uname_tag(name, rng.choice(WECOM_ORGS), "font-size:15px;font-weight:500;")
            if (not is_grp and rng.random() < 0.2)
            else uname_tag(name, "font-size:15px;font-weight:500;")
        )
        sub_html = (
            f"{uname_tag(pick_name(rng, 'cn'), f'font-size:13px;color:{sub};')}<span style='font-size:13px;color:{sub};'>: [图片]</span>"
            if is_grp and rng.random() < 0.6
            else f"<span style='font-size:13px;color:{sub};'>{html.escape(pick_msg(rng))}</span>"
        )
        rows.append(
            f"<div style='display:flex;align-items:center;gap:12px;padding:10px 14px;border-bottom:1px solid {border};'>"
            f"{av_html}<div style='flex:1;min-width:0;'>"
            f"<div style='display:flex;justify-content:space-between;'>{name_html}<span style='font-size:11px;color:{sub};'>{rng.choice(TIMES)}</span></div>"
            f"<div style='margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'>{sub_html}</div></div></div>"
        )
    return base_page(f"<div style='height:46px;display:flex;align-items:center;padding:0 16px;border-bottom:1px solid {border};font-weight:600;font-size:17px;'>消息</div><div style='padding-bottom:44px;'>{''.join(rows)}</div>", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_forum_thread(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#0d1117" if dark else "#f6f8fa"
    card = "#161b22" if dark else "#ffffff"
    fg = "#e6edf3" if dark else "#1f2328"
    sub = "#8b949e" if dark else "#656d76"
    border = "#30363d" if dark else "#d0d7de"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)
    op = pick_name(rng)
    replies = "".join(
        f"<div style='background:{card};border:1px solid {border};border-radius:8px;margin-top:12px;overflow:hidden;'>"
        f"<div style='display:flex;align-items:center;gap:8px;padding:9px 12px;border-bottom:1px solid {border};background:{bg};'>"
        f"{avatar_tag(pool.sample_avatar(rng, n), 26, '50%')}{uname_tag(n, 'font-size:13px;font-weight:600;')}<span style='font-size:12px;color:{sub};'>commented {rng.choice(TIMES)}</span></div>"
        f"<div style='padding:11px 12px;font-size:14px;line-height:1.55;'>{html.escape(pick_msg(rng))}</div></div>"
        for n in [pick_name(rng) for _ in range(max(4, height // 155))]
    )
    body = f"<div style='padding:14px 14px 48px;'><h1 style='font-size:19px;font-weight:700;margin-bottom:8px;'>{html.escape(pick_title(rng))}</h1><div style='display:flex;align-items:center;gap:8px;margin-bottom:12px;'>{avatar_tag(pool.sample_avatar(rng, op), 24, '50%')}{uname_tag(op, 'font-size:13px;font-weight:600;')}<span style='font-size:12px;color:{sub};'>opened · {rng.choice(TIMES)}</span></div>{replies}</div>"
    return base_page(body, "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_profile_card(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#0f1115" if dark else "#ffffff"
    fg = "#f3f4f6" if dark else "#111827"
    sub = "#9ca3af" if dark else "#6b7280"
    border = "#22252b" if dark else "#eceef0"
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=False)
    name = pick_name(rng)
    av = pool.sample_avatar(rng, name)
    big_av = rng.choice([68, 78])
    posts = "".join(
        f"<div style='display:flex;gap:10px;padding:12px 16px;border-bottom:1px solid {border};'>{avatar_tag(av, 38, '50%')}<div><div>{uname_tag(name, 'font-size:14px;font-weight:600;')} <span style='font-size:12px;color:{sub};'>· {rng.choice(TIMES)}</span></div><div style='font-size:14px;line-height:1.5;margin-top:4px;'>{html.escape(pick_msg(rng))}</div></div></div>"
        for _ in range(4)
    )
    body = f"<div style='height:110px;background:linear-gradient(120deg,#3b82f6,#8b5cf6);'></div><div style='padding:0 16px 14px;border-bottom:1px solid {border};'><div style='margin-top:-{big_av//2}px;display:flex;justify-content:space-between;align-items:flex-end;'>{avatar_tag(av, big_av, '50%', f'border:3px solid {bg};')}<span style='padding:6px 16px;border-radius:18px;border:1px solid {border};font-size:13px;'>关注</span></div><div style='margin-top:10px;'>{uname_tag(name, 'font-size:20px;font-weight:700;')}</div><div style='margin-top:2px;'>{uname_tag(rng.choice(HANDLES), f'font-size:13px;color:{sub};')}</div></div><div style='padding-bottom:44px;'>{posts}</div>"
    return base_page(body, "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_neg_home_screen(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    c1, c2 = rng.choice([("#1d4ed8", "#7c3aed"), ("#0f172a", "#334155"), ("#38bdf8", "#818cf8"), ("#0ea5e9", "#10b981")])
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=True)
    app_names = [
        "即梦AI", "蒲公英", "Claude", "菜鸟", "Gemini", "Google", "云闪付", "DeepSeek",
        "Kimi", "幻灯片", "地图", "照片", "千问", "备忘录", "日历", "相机", "全球网测", "天气",
    ]
    cols = 6 if width >= 700 else 4
    chosen = rng.sample(app_names, k=min(len(app_names), cols * 4))
    grid_items = "".join(
        f"<div style='display:flex;flex-direction:column;align-items:center;gap:5px;'>"
        f"{make_app_logo_html(rng, pool, size=54, radius=13)}"
        f"<span style='font-size:11px;color:#fff;text-shadow:0 1px 2px rgba(0,0,0,0.55);'>{name}</span></div>"
        for name in chosen
    )
    wallpaper = (
        f"<img src='{pool.random_photo(rng)}' style='position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:0.55;'/>"
        if rng.random() < 0.65
        else ""
    )
    body = f"<div style='position:relative;min-height:{height}px;overflow:hidden;'>{wallpaper}<div style='position:relative;z-index:2;padding:{54 if sb else 22}px 18px 110px;'><div style='display:grid;grid-template-columns:repeat({cols},1fr);gap:18px 10px;'>{grid_items}</div></div></div>"
    return base_page(body, "", f"linear-gradient(150deg,{c1},{c2})", "#fff", rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_neg_control_center(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.8
    bg = "#1b1d24" if dark else "#cbd5e1"
    card = "rgba(32,33,38,0.88)" if dark else "rgba(255,255,255,0.78)"
    fg = "#ffffff" if dark else "#111827"
    sb, hb = maybe_mobile_chrome(rng, width, dark=dark, overlay_top=True, overlay_bottom=True)
    btn_list = [
        f"<div style='background:{card};border-radius:18px;height:68px;display:flex;align-items:center;justify-content:center;'>"
        f"<div style='width:46px;height:46px;border-radius:50%;background:{col};color:#fff;font-size:19px;display:flex;align-items:center;justify-content:center;'>{ico}</div></div>"
        for ico, col in [("✈", "#4b5563"), ("📡", "#2563eb"), ("📶", "#2563eb"), ("ᛒ", "#2563eb"), ("🌙", "#6366f1"), ("🔒", "#4b5563"), ("🔔", "#374151"), ("📷", "#374151"), ("⏱", "#374151"), ("◎", "#374151"), ("▦", "#374151"), ("🔦", "#4b5563")]
    ]
    if width >= 900:
        # iPadOS / macOS blurred desktop with top-right Control Center overlay
        body = (
            f"<div style='position:relative;height:{height}px;overflow:hidden;'>"
            f"<img src='{pool.random_photo(rng)}' style='width:100%;height:100%;object-fit:cover;filter:blur(18px) brightness(0.62);transform:scale(1.08);'/>"
            f"<div style='position:absolute;top:44px;right:34px;width:360px;display:grid;grid-template-columns:repeat(4,1fr);gap:12px;'>{''.join(btn_list)}</div>"
            f"</div>"
        )
        return base_page(body, "", bg, fg, rng.choice(FONTS))
    body = f"<div style='padding:{60 if sb else 28}px 20px;max-width:440px;margin:0 auto;display:grid;grid-template-columns:repeat(4,1fr);gap:12px;'>{''.join(btn_list[:8])}</div>"
    return base_page(body, "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_neg_file_manager(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#141416" if dark else "#f8f9fa"
    card = "#1f1f23" if dark else "#ffffff"
    fg = "#f0f0f0" if dark else "#1f2328"
    sub = "#8e8e93" if dark else "#6b7280"
    border = "#2c2c30" if dark else "#e5e7eb"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=card)
    files = [("W", "#2563eb", "2026_Q4_产品路线图.docx"), ("PDF", "#dc2626", "端侧推理报告.pdf"), ("X", "#16a34a", "标注清单.xlsx"), ("📁", "#38bdf8", "设计素材备份"), ("ZIP", "#7c3aed", "onnx_release.zip")]
    rows = "".join(f"<div style='display:flex;align-items:center;gap:12px;padding:12px 15px;background:{card};border-bottom:1px solid {border};'><div style='width:40px;height:40px;border-radius:10px;background:{col};color:#fff;font-weight:700;font-size:13px;display:flex;align-items:center;justify-content:center;'>{t}</div><div><div style='font-size:14px;font-weight:600;'>{fn}</div><div style='font-size:12px;color:{sub};'>Files App · {rng.choice(TIMES)}</div></div></div>" for t, col, fn in files * 2)
    return base_page(f"<div style='background:{card};padding:12px 16px;font-size:18px;font-weight:700;border-bottom:1px solid {border};'>最近项目</div>{rows}", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_neg_appstore_music(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    dark = rng.random() < 0.35
    bg = "#111113" if dark else "#ffffff"
    fg = "#f3f4f6" if dark else "#111827"
    sub = "#9ca3af" if dark else "#6b7280"
    border = "#242428" if dark else "#eceef0"
    sb, hb = maybe_mobile_chrome(rng, width, dark, top_bg=bg)
    apps = ["极简天气", "番茄专注", "全能扫描王", "记账本 Pro", "轻笔记", "像素修图", "离线词典", "优享影视", "云听音乐", "快盘云"]
    rows = "".join(
        f"<div style='display:flex;align-items:center;gap:12px;padding:10px 14px;border-bottom:1px solid {border};'>"
        f"{make_app_logo_html(rng, pool, size=46, radius=10)}"
        f"<div style='flex:1;min-width:0;'><div style='font-size:15px;font-weight:600;'>{t}</div>"
        f"<div style='font-size:12px;color:{sub};'>官方精选 · 4.{rng.randint(5,9)}分</div></div>"
        f"<span style='background:{'#27272a' if dark else '#eff6ff'};color:#2563eb;font-size:12px;font-weight:700;padding:4px 12px;border-radius:14px;'>获取</span></div>"
        for t in rng.sample(apps, k=8)
    )
    return base_page(f"<div style='padding:12px 16px;border-bottom:1px solid {border};font-size:20px;font-weight:800;'>免费排行榜</div>{rows}", "", bg, fg, rng.choice(FONTS), status_bar=sb, home_bar=hb)


def render_neg_promo_table(rng: random.Random, pool: AvatarPool, width: int, height: int) -> str:
    """Standalone promo poster / membership price list / recharge table hard negative (0 boxes!)."""
    sb, hb = maybe_mobile_chrome(rng, width, dark=True, overlay_top=True, overlay_bottom=True)
    bg_grad = rng.choice([
        "linear-gradient(155deg,#5a66df,#7681f0)",
        "linear-gradient(155deg,#1d4ed8,#4338ca)",
        "linear-gradient(155deg,#991b1b,#e11d48)",
        "linear-gradient(155deg,#0f172a,#1e293b)",
    ])
    body = (
        f"<div style='min-height:{height}px;background:{bg_grad};padding:{64 if sb else 28}px 16px 64px;'>"
        f"<div style='text-align:center;color:#fff;font-size:20px;font-weight:900;margin-bottom:14px;text-shadow:0 2px 6px rgba(0,0,0,0.4);'>"
        f"{rng.choice(['会员年卡限时大促', '官方直充价目表', '热门应用权益对比', '年度精选服务榜单'])}</div>"
        f"{make_promo_table_html(rng, pool, compact=False)}"
        f"<div style='margin-top:14px;'>{make_promo_table_html(rng, pool, compact=True)}</div></div>"
    )
    return base_page(body, "", "#111", "#fff", rng.choice(FONTS), status_bar=sb, home_bar=hb)


# ---------------------------------------------------------------------------
# Template registry & viewports
# ---------------------------------------------------------------------------

DESKTOP_TEMPLATES = {
    "xhs_web_desktop",
    "wechat_pc_desktop",
    "bilibili_web_desktop",
    "weibo_web_desktop",
    "douyin_web_desktop",
    "pc_web_negatives",
}

TEMPLATES = [
    # High-priority PC Desktop / Wide Web templates (33%)
    ("xhs_web_desktop", 0.09, render_xhs_web_desktop),
    ("wechat_pc_desktop", 0.11, render_wechat_pc_desktop),
    ("bilibili_web_desktop", 0.04, render_bilibili_web_desktop),
    ("weibo_web_desktop", 0.04, render_weibo_web_desktop),
    ("douyin_web_desktop", 0.03, render_douyin_web_desktop),
    ("pc_web_negatives", 0.04, render_pc_web_negatives),
    # Mobile Chinese apps (48%)
    ("wechat_chat", 0.07, render_wechat_chat),
    ("wechat_channels_comments", 0.07, render_wechat_channels_comments),
    ("wechat_channels_player", 0.04, render_wechat_channels_player),
    ("livestream_room", 0.055, render_livestream_room),
    ("xhs_feed", 0.06, render_xhs_feed),
    ("xhs_detail", 0.06, render_xhs_detail),
    ("douyin_video", 0.04, render_douyin_video),
    ("douyin_comments", 0.05, render_douyin_comments),
    ("weibo_feed", 0.04, render_weibo_feed),
    ("weibo_comments", 0.03, render_weibo_comments),
    ("ecommerce_reviews", 0.03, render_ecommerce_reviews),
    # General / international apps (13% — boosted X/Twitter social_feed!)
    ("social_feed", 0.07, render_social_feed),
    ("comment_section", 0.03, render_comment_section),
    ("discord_slack", 0.02, render_discord_slack),
    ("contact_list", 0.02, render_contact_list),
    ("forum_thread", 0.015, render_forum_thread),
    ("profile_card", 0.015, render_profile_card),
    # Mobile/OS & promo/app-list hard negatives (12%)
    ("neg_home_screen", 0.025, render_neg_home_screen),
    ("neg_control_center", 0.03, render_neg_control_center),
    ("neg_file_manager", 0.015, render_neg_file_manager),
    ("neg_appstore_music", 0.025, render_neg_appstore_music),
    ("neg_promo_table", 0.045, render_neg_promo_table),
]

EXTRACT_BOXES_JS = """
() => {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const results = [];
  const els = document.querySelectorAll('[data-mask]');
  for (const el of els) {
    const label = el.getAttribute('data-mask');
    let rect = null;
    if (label === 'username') {
      const range = document.createRange();
      range.selectNodeContents(el);
      const rects = Array.from(range.getClientRects()).filter(r => r.width > 1 && r.height > 1);
      if (rects.length > 0) {
        const x1 = Math.min(...rects.map(r => r.left));
        const y1 = Math.min(...rects.map(r => r.top));
        const x2 = Math.max(...rects.map(r => r.right));
        const y2 = Math.max(...rects.map(r => r.bottom));
        rect = { left: x1, top: y1, right: x2, bottom: y2, width: x2 - x1, height: y2 - y1 };
      }
    }
    if (!rect) rect = el.getBoundingClientRect();
    if (rect.width < 6 || rect.height < 6) continue;
    let cx1 = Math.max(0, Math.min(vw, rect.left));
    let cy1 = Math.max(0, Math.min(vh, rect.top));
    let cx2 = Math.max(0, Math.min(vw, rect.right));
    let cy2 = Math.max(0, Math.min(vh, rect.bottom));
    // Clip strictly against any overflow:hidden/clip/auto/scroll ancestor container
    let anc = el.parentElement;
    while (anc && anc !== document.documentElement) {
      const cs = window.getComputedStyle(anc);
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const ar = anc.getBoundingClientRect();
        if (cs.overflowX !== 'visible') {
          cx1 = Math.max(cx1, ar.left);
          cx2 = Math.min(cx2, ar.right);
        }
        if (cs.overflowY !== 'visible') {
          cy1 = Math.max(cy1, ar.top);
          cy2 = Math.min(cy2, ar.bottom);
        }
      }
      anc = anc.parentElement;
    }
    const cw = cx2 - cx1;
    const ch = cy2 - cy1;
    if (cw < 6 || ch < 6) continue;
    if ((cw * ch) / (rect.width * rect.height) < 0.40) continue;
    const pts = [
      [cx1 + cw * 0.5, cy1 + ch * 0.5],
      [cx1 + cw * 0.25, cy1 + ch * 0.25],
      [cx1 + cw * 0.75, cy1 + ch * 0.25],
      [cx1 + cw * 0.25, cy1 + ch * 0.75],
      [cx1 + cw * 0.75, cy1 + ch * 0.75],
    ];
    let hits = 0;
    for (const [px, py] of pts) {
      const topEl = document.elementFromPoint(px, py);
      if (topEl && (topEl === el || el.contains(topEl))) hits += 1;
    }
    if (hits < 3) continue;
    results.push({ label, x: cx1, y: cy1, w: cw, h: ch });
  }
  return results;
}
"""


def find_browser_executable() -> str:
    for candidate in [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]:
        if Path(candidate).exists():
            return candidate
    raise FileNotFoundError("Neither Chrome nor Edge executable was found.")


def apply_screenshot_degradation(img: Image.Image, rng: random.Random) -> Image.Image:
    if rng.random() < 0.14:
        img = img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.3, 0.65)))
    if rng.random() < 0.5:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=rng.randint(56, 88))
        buf.seek(0)
        img = Image.open(buf).convert("RGB")
    return img


def random_user_snip_crop(
    img: Image.Image,
    boxes: list[dict[str, Any]],
    rng: random.Random,
) -> tuple[Image.Image, list[dict[str, Any]]]:
    """Simulate messy, arbitrary rectangular user snips (partial cards, clipped strips, no chrome!)."""
    w, h = img.size
    if w < 300 or h < 300:
        return img, boxes

    best_rect: tuple[int, int, int, int] | None = None
    best_slivers = 10**9
    for _ in range(8):
        # Random crop covering 38%..92% of width and 32%..92% of height
        cw = max(240, int(w * rng.uniform(0.38, 0.92)))
        ch = max(200, int(h * rng.uniform(0.32, 0.92)))
        x0 = rng.randint(0, max(0, w - cw))
        y0 = rng.randint(0, max(0, h - ch))
        x1, y1 = x0 + cw, y0 + ch
        slivers = 0
        for b in boxes:
            bx, by, bw, bh = b["bbox"]
            nw = min(float(x1), bx + bw) - max(float(x0), bx)
            nh = min(float(y1), by + bh) - max(float(y0), by)
            if nw > 2.0 and nh > 2.0:
                vis = (nw * nh) / max(1.0, bw * bh)
                if 0.05 < vis < 0.30:
                    slivers += 1
        if slivers < best_slivers:
            best_slivers = slivers
            best_rect = (x0, y0, x1, y1)
            if slivers == 0:
                break

    assert best_rect is not None
    x0, y0, x1, y1 = best_rect
    cropped = img.crop((x0, y0, x1, y1))
    new_boxes: list[dict[str, Any]] = []
    for b in boxes:
        bx, by, bw, bh = b["bbox"]
        bx2, by2 = bx + bw, by + bh
        nx1 = max(float(x0), bx)
        ny1 = max(float(y0), by)
        nx2 = min(float(x1), bx2)
        ny2 = min(float(y1), by2)
        nw = nx2 - nx1
        nh = ny2 - ny1
        if nw < 6.0 or nh < 6.0:
            continue
        vis = (nw * nh) / max(1.0, bw * bh)
        if vis < 0.30:
            continue
        new_boxes.append({
            "label": b["label"],
            "bbox": [round(nx1 - x0, 2), round(ny1 - y0, 2), round(nw, 2), round(nh, 2)],
        })
    return cropped, new_boxes


def sample_viewport(rng: random.Random, template_name: str) -> tuple[int, int, float]:
    if template_name in DESKTOP_TEMPLATES:
        w, h = rng.choice([(1280, 760), (1440, 860), (1600, 920), (1120, 720)])
        dpr = rng.choice([1.0, 1.25])
        return w, h, dpr
    if template_name in ("xhs_feed", "xhs_detail", "douyin_video", "douyin_comments", "wechat_channels_comments", "wechat_channels_player", "livestream_room"):
        w, h = rng.choice([(375, 812), (390, 844), (412, 915), (430, 932)])
        dpr = rng.choice([1.5, 2.0])
        return w, h, dpr
    if template_name in ("discord_slack", "forum_thread", "social_feed", "neg_home_screen", "neg_control_center", "neg_file_manager") and rng.random() < 0.45:
        w, h = rng.choice([(820, 640), (1024, 720), (1280, 820)])
        return w, h, 1.0
    w, h = rng.choice([(375, 812), (390, 844), (412, 915), (430, 932), (390, 660)])
    return w, h, rng.choice([1.5, 2.0])


async def worker(
    worker_id: int,
    browser: Browser,
    jobs: list[tuple[int, str]],
    pool: AvatarPool,
    out_img_dir: Path,
    base_seed: int,
    crop_prob: float,
    records: list[dict[str, Any]],
    pbar: tqdm,
) -> None:
    template_map = {name: fn for name, _, fn in TEMPLATES}
    context = await browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1.5)
    setattr(context, "_cur_dpr", 1.5)
    page = await context.new_page()

    for idx, tname in jobs:
        rng = random.Random(base_seed + idx * 1009 + worker_id)
        vw, vh, dpr = sample_viewport(rng, tname)
        if getattr(context, "_cur_dpr", None) != dpr:
            await context.close()
            context = await browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=dpr)
            setattr(context, "_cur_dpr", dpr)
            page = await context.new_page()
        else:
            await page.set_viewport_size({"width": vw, "height": vh})

        doc_html = template_map[tname](rng, pool, vw, vh)
        await page.set_content(doc_html, wait_until="load")
        if tname not in ("douyin_video", "douyin_comments", "wechat_pc_desktop", "douyin_web_desktop") and rng.random() < 0.35:
            await page.evaluate(f"window.scrollTo(0, {rng.randint(20, 180)})")

        raw_boxes = await page.evaluate(EXTRACT_BOXES_JS)
        png_bytes = await page.screenshot(type="png")
        img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        img_w, img_h = img.size
        sx, sy = img_w / vw, img_h / vh
        boxes = [
            {"label": b["label"], "bbox": [round(b["x"] * sx, 2), round(b["y"] * sy, 2), round(b["w"] * sx, 2), round(b["h"] * sy, 2)]}
            for b in raw_boxes
            if b["w"] * sx >= 6 and b["h"] * sy >= 6
        ]

        # Apply arbitrary messy user-snip random crop to ~55% of renders!
        is_cropped = False
        if rng.random() < crop_prob:
            img, boxes = random_user_snip_crop(img, boxes, rng)
            is_cropped = True

        img = apply_screenshot_degradation(img, rng)
        w_out, h_out = img.size
        tag = f"{tname}_snip" if is_cropped else tname
        fname = f"synth_{idx:05d}_{tag}.jpg"
        img.save(out_img_dir / fname, format="JPEG", quality=92)
        records.append({
            "file_name": fname,
            "width": w_out,
            "height": h_out,
            "template": tname,
            "cropped": is_cropped,
            "boxes": boxes,
        })
        pbar.update(1)

    await context.close()


async def run(num_samples: int, workers: int, seed: int, crop_prob: float) -> None:
    out_img_dir = SYNTH_DIR / "images"
    out_img_dir.mkdir(parents=True, exist_ok=True)
    pool = AvatarPool(RAW_AVATAR_DIR)

    rng = random.Random(seed)
    names = [t[0] for t in TEMPLATES]
    weights = [t[1] for t in TEMPLATES]
    chosen = rng.choices(names, weights=weights, k=num_samples)
    buckets: list[list[tuple[int, str]]] = [[] for _ in range(workers)]
    for i, job in enumerate(enumerate(chosen)):
        buckets[i % workers].append(job)

    exe = find_browser_executable()
    print(f"[SyntheticGen v3] Rendering {num_samples} screenshots (crop_prob={crop_prob}) with {workers} workers via {exe}")
    records: list[dict[str, Any]] = []
    pbar = tqdm(total=num_samples, desc="synth-v3:render")
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=exe, headless=True)
        await asyncio.gather(
            *[worker(wid, browser, buckets[wid], pool, out_img_dir, seed, crop_prob, records, pbar) for wid in range(workers)]
        )
        await browser.close()
    pbar.close()

    records.sort(key=lambda r: r["file_name"])
    meta_path = SYNTH_DIR / "annotations.json"
    meta_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    n_av = sum(1 for r in records for b in r["boxes"] if b["label"] == "avatar")
    n_un = sum(1 for r in records for b in r["boxes"] if b["label"] == "username")
    n_crop = sum(1 for r in records if r["cropped"])
    print(f"[SyntheticGen v3] Done: {len(records)} images ({n_crop} random snips) | avatars={n_av} | usernames={n_un}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--num-samples", type=int, default=3200)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--seed", type=int, default=3030)
    ap.add_argument("--crop-prob", type=float, default=0.52)
    args = ap.parse_args()
    asyncio.run(run(args.num_samples, args.workers, args.seed, args.crop_prob))


if __name__ == "__main__":
    main()
