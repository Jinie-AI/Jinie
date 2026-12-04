"""Brand colours for a generated app, chosen from the business type and style the intake model predicted.

Used only when the customer has not picked colours themselves; the design controls can still change everything.
"""

# business -> style -> (primary, secondary/background tint, accent)
PALETTES = {
    "food": {"minimal": ("#c2410c", "#fff4ec", "#65a30d"), "playful": ("#e8467c", "#fff0f5", "#f59e0b"),
             "luxury": ("#7c2d12", "#fbf3ea", "#b08d57")},
    "clothing": {"minimal": ("#1f2937", "#f4f4f5", "#d97706"), "playful": ("#7c3aed", "#f5f0ff", "#f43f5e"),
                 "luxury": ("#111111", "#f6f2ea", "#b8975a")},
    "electronics": {"minimal": ("#2563eb", "#eef4ff", "#0ea5e9"), "playful": ("#4f46e5", "#eef0ff", "#22c55e"),
                    "luxury": ("#0f172a", "#eef1f6", "#c0a062")},
    "furniture": {"minimal": ("#7c5c3e", "#f7f1ea", "#4d7c0f"), "playful": ("#c2410c", "#fff5ed", "#0d9488"),
                  "luxury": ("#3f2a1d", "#f6efe6", "#b08d57")},
    "beauty": {"minimal": ("#be5a7a", "#fdf2f6", "#a16207"), "playful": ("#db2777", "#fdf0f7", "#8b5cf6"),
               "luxury": ("#5b2333", "#f9f1f3", "#c9a227")},
    "books": {"minimal": ("#1e3a5f", "#f1f4f8", "#b45309"), "playful": ("#0d9488", "#effbf9", "#f97316"),
              "luxury": ("#3b1f2b", "#f7f1ec", "#b08d57")},
    "flowers": {"minimal": ("#be185d", "#fdf2f8", "#15803d"), "playful": ("#ec4899", "#fff0f7", "#84cc16"),
                "luxury": ("#4a1d3f", "#f9f0f5", "#c9a227")},
    "accessories": {"minimal": ("#374151", "#f3f4f6", "#b45309"), "playful": ("#0891b2", "#ecfbff", "#f43f5e"),
                    "luxury": ("#1c1917", "#f5f1ea", "#b8975a")},
    "jewellery": {"minimal": ("#475569", "#f4f6f8", "#94a3b8"), "playful": ("#a21caf", "#fbf0fd", "#f59e0b"),
                  "luxury": ("#1a1a1a", "#f7f3ec", "#c5a253")},
    "repair": {"minimal": ("#0f766e", "#edfaf8", "#f59e0b"), "playful": ("#2563eb", "#eef4ff", "#f97316"),
               "luxury": ("#0f172a", "#eef1f6", "#c0a062")},
    "services": {"minimal": ("#0e7490", "#ecfbfe", "#16a34a"), "playful": ("#7c3aed", "#f5f0ff", "#14b8a6"),
                 "luxury": ("#1e293b", "#f1f3f7", "#b8975a")},
}


def brand_design(business, style):
    styles = PALETTES.get(business) or PALETTES["clothing"]
    primary, secondary, accent = styles.get(style) or styles["minimal"]
    font = "serif" if style == "luxury" else "sans"
    return {"primary": primary, "secondary": secondary, "accent": accent, "font": font, "bodyFont": font}
