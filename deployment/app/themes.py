"""Catalogue des themes (disciplines) pour l'onboarding etudiant.

Les valeurs canoniques sont les disciplines presentes dans les metadonnees
des cours (colonne `field`, en chinois). On expose un libelle francais pour
l'affichage, conformement a la contrainte de traduction FR du projet.
"""

THEME_CATALOG = {
    "计算机科学与技术": "Informatique",
    "数学": "Mathématiques",
    "物理学": "Physique",
    "艺术学": "Arts",
    "外国语言文学": "Langues étrangères",
    "中国语言文学": "Langue et littérature chinoises",
    "历史学": "Histoire",
    "哲学": "Philosophie",
    "心理学": "Psychologie",
    "应用经济学": "Économie appliquée",
    "工商管理": "Management",
    "管理科学与工程": "Ingénierie de gestion",
    "临床医学": "Médecine clinique",
    "生物学": "Biologie",
    "政治学": "Sciences politiques",
    "教育学": "Sciences de l'éducation",
}

# Mots-cles de titre (chinois ou francais) permettant de rattacher un cours
# eligible a un theme lorsque la colonne `field` est absente. Sert uniquement
# au profil de contenu thematique et a l'affichage de la discipline.
THEME_TITLE_KEYWORDS = {
    "计算机科学与技术": [
        "计算机", "编程", "程序设计", "算法", "软件", "数据库", "人工智能",
        "大数据", "数据挖掘", "数据分析", "数据科学", "机器学习", "深度学习",
        "神经网络", "区块链", "python", "java", "网络", "信息安全", "操作系统",
        "数据结构", "可视化", "自然语言", "推荐系统", "5g", "云计算", "物联网",
        "互联网",
    ],
    "数学": [
        "数学", "微积分", "线性代数", "概率", "统计", "几何", "代数", "数值",
        "微分", "积分", "数理", "运筹", "离散",
    ],
    "物理学": [
        "物理", "力学", "电磁", "光学", "量子", "热学", "相对论",
    ],
    "艺术学": [
        "艺术", "音乐", "美术", "绘画", "摄影", "影视", "电影", "舞蹈",
        "戏剧", "雕塑", "书法", "视觉传达",
    ],
    "外国语言文学": [
        "英语", "法语", "日语", "德语", "俄语", "韩语", "外语", "翻译",
        "西班牙语", "阿拉伯语",
    ],
    "中国语言文学": [
        "文学", "语文", "汉语", "诗词", "古文", "现代汉语", "语言学", "写作",
    ],
    "历史学": ["历史", "史学", "考古", "文献"],
    "哲学": ["哲学", "伦理", "逻辑", "宗教", "美学"],
    "心理学": ["心理", "认知", "情绪", "人格", "咨询"],
    "应用经济学": [
        "经济", "金融", "贸易", "投资", "会计", "财政", "税收", "市场",
    ],
    "工商管理": [
        "工商管理", "企业管理", "营销", "领导力", "创业", "人力资源",
        "品牌", "商务",
    ],
    "管理科学与工程": [
        "系统工程", "项目管理", "运筹", "供应链", "信息管理", "工程管理",
        "工业工程",
    ],
    "临床医学": [
        "临床", "医学", "护理", "药物", "解剖", "病理", "诊断", "治疗",
    ],
    "生物学": ["生物", "生态", "生命", "基因", "细胞", "遗传"],
    "政治学": ["政治", "国际关系", "公共政策", "外交", "公共管理"],
    "教育学": [
        "教育", "教学", "教师", "课堂", "慕课", "mooc", "一流课程", "混合式",
        "在线课程", "学习分析", "课程思政",
    ],
}

# Nombre minimal / maximal de themes a choisir a l'inscription
MIN_THEMES = 3
MAX_THEMES = 5


def theme_choices(available=None):
    """Liste ordonnee {value, label} pour le frontend.

    `available` permet de ne proposer que les themes effectivement rattaches
    a au moins un cours du perimetre pedagogique.
    """

    return [
        {"value": value, "label": label}
        for value, label in THEME_CATALOG.items()
        if available is None or value in available
    ]


def is_valid_theme(theme):
    return theme in THEME_CATALOG
