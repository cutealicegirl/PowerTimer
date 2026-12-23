# -*- coding: utf-8 -*-
"""图片背景自适应对比度决策（共享层，无 UI 依赖）。

设计原因：
旧版只按用户自选的字体颜色决定遮罩深浅，遇到「深色字 + 深色照片」或
「浅色字 + 浅色照片」时整页不可读。现由前端把图片缩到 48×48 采样出
Mean / LightRatio / ContrastRisk，后端统一按
    score = Mean * 0.72 + LightRatio * 0.28
决策深浅文字方案，并给出 32%–62% 自适应暗层或不透明浅层 + 柔光。

采样指标只用于计算，不暴露给用户；界面提示全部采用用户视角的一句话。
"""


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def decide(mean, light_ratio, contrast_risk=0.0):
    """返回主题决策字典；mean/light_ratio/contrast_risk 均为 0..1。"""
    try:
        mean = clamp(float(mean), 0.0, 1.0)
        light_ratio = clamp(float(light_ratio), 0.0, 1.0)
        contrast_risk = clamp(float(contrast_risk), 0.0, 1.0)
    except Exception:
        mean, light_ratio, contrast_risk = 0.9, 0.9, 0.0

    score = mean * 0.72 + light_ratio * 0.28
    is_dark = score < 0.52
    tone = "dark" if is_dark else "light"

    if is_dark:
        # 近黑高不透明柔光 + 32%–62% 自适应暗层，保证浅色语义文字可读。
        scrim = clamp(0.32 + (0.52 - score) * 0.42 + contrast_risk * 0.10,
                      0.32, 0.62)
        scrim_color = "8,11,18"
        glow = "rgba(8,11,18,0.78)"
        popup_bg = "rgba(18,23,34,0.97)"
        accent_text = "#34D399"
        ink = "#F5F7FA"
        ink_2 = "#C9D2DF"
        muted = "#96A3B5"
        surface = "rgba(13,18,28,0.42)"
        border = "rgba(255,255,255,0.14)"
    else:
        # 浅色图用轻度白层 + 白色柔光，维持浅灰白卡片的清透感。
        scrim = clamp(0.24 + (score - 0.52) * 0.22 + contrast_risk * 0.08,
                      0.18, 0.48)
        scrim_color = "255,255,255"
        glow = "rgba(255,255,255,0.82)"
        popup_bg = "rgba(255,255,255,0.98)"
        accent_text = "#047857"
        ink = "#171A22"
        ink_2 = "#4B5261"
        muted = "#6E7687"
        surface = "rgba(255,255,255,0.56)"
        border = "rgba(233,237,243,0.90)"

    return {
        "tone": tone,
        "score": round(score, 4),
        "scrim": round(scrim, 4),
        "scrimColor": scrim_color,
        "glow": glow,
        # 下拉浮层不可透明，避免透出背景图影响阅读。
        "popupBg": popup_bg,
        "accentText": accent_text,
        "ink": ink,
        "ink2": ink_2,
        "muted": muted,
        "surface": surface,
        "border": border,
    }


def solid_tokens(ink="#171A22"):
    """纯色背景模式下的主题令牌；同样走 DynamicResource 等价变量。"""
    return {
        "tone": "solid",
        "scrim": 0.0,
        "scrimColor": "255,255,255",
        "glow": "none",
        "popupBg": "rgba(255,255,255,0.98)",
        "accentText": "#047857",
        "ink": ink,
        "ink2": "#4B5261",
        "muted": "#6E7687",
        "surface": "#FFFFFF",
        "border": "#E9EDF3",
    }
