"""Versioned catalog for the Perfis v1 profile engine.

All weights/options/text rules live here. `PROFILES_VERSION` changes whenever
weights, rule texts or quiz options change (e.g. perfis-v2), together with the
test cases in tests/test_profiles.py.
"""

from __future__ import annotations

import re

PROFILES_VERSION = "perfis-v1"
UNIT = 420
PROFILE_IDS = ["protector", "selective", "performance", "investigator", "transformer", "conscious"]
PROFILE_ORDER = {profile_id: index for index, profile_id in enumerate(PROFILE_IDS)}

GOAL_POINTS = 6 * UNIT
BEHAVIOR_POINTS = 3 * UNIT
PRIORITY_POINTS = 2 * UNIT
RESTRICTION_POINTS_PER_ITEM = UNIT
RESTRICTION_POINT_CAP = 2
MIN_TOTAL_UNITS = 3 * UNIT
SECONDARY_THRESHOLD_PERCENT = 25


def normalize_language(language) -> str:
    return "en" if str(language or "").strip().lower().startswith("en") else "pt-BR"


def pick(value, language: str = "pt-BR") -> str:
    """Pick the localized string from a {"pt": ..., "en": ...} mapping."""
    if isinstance(value, dict):
        lang = normalize_language(language)
        return str(value.get(lang) or value.get("pt") or "")
    return str(value or "")


PROFILES = {
    "protector": {
        "name": {"pt": "O Protetor", "en": "The Protector"},
        "focus": {"pt": "Escolher pensando em quem está à mesa", "en": "Choosing with everyone at the table in mind"},
        "color": "#F4846A",
        "default_highlight": {"pt": "Pela família", "en": "For the family"},
        "default_priorities": ["added_sugar", "additives"],
        "resource": {
            "title": {"pt": "Perfis da família", "en": "Family profiles"},
            "text": {
                "pt": "Adicione perfis da família e veja a compatibilidade de cada produto para cada pessoa.",
                "en": "Add family profiles and see each product's compatibility for every person.",
            },
        },
        "message": {
            "pt": "Você escolhe pensando em quem está à mesa. Mostramos a compatibilidade de cada produto para cada pessoa da sua família.",
            "en": "You choose with the people at your table in mind. We show how compatible each product is for every person in your family.",
        },
        "secondary_message": {
            "pt": "E, como você também escolhe pela família, mostramos se o produto serve para cada pessoa.",
            "en": "And because you also choose for your family, we show whether the product works for each person.",
        },
        "mission": {
            "text": {
                "pt": "Escolher pensando em todo mundo da casa, com os alertas de cada pessoa.",
                "en": "Choose with everyone at home in mind, using each person's alerts.",
            },
            "metric": "family_checked_products",
            "metric_label": {"pt": "Produtos conferidos", "en": "Products checked"},
        },
    },
    "selective": {
        "name": {"pt": "O Seletivo", "en": "The Selective"},
        "focus": {"pt": "Achar rápido o que combina com as restrições", "en": "Quickly finding what fits your restrictions"},
        "color": "#9E4F18",
        "default_highlight": {"pt": "Só o que combina", "en": "Only what fits"},
        "default_priorities": ["added_sugar", "sodium"],
        "resource": {
            "title": {"pt": "Filtro do que combina", "en": "Fits-you filter"},
            "text": {
                "pt": "Use os filtros para achar rápido os produtos que combinam com você.",
                "en": "Use filters to quickly find products that fit your restrictions.",
            },
        },
        "message": {
            "pt": "Você precisa ter certeza do que pode comer. Destacamos alertas de restrição e filtramos o que não combina com você.",
            "en": "You need to be sure about what you can eat. We highlight restriction alerts and filter out what does not fit you.",
        },
        "secondary_message": {
            "pt": "E, como há itens que você precisa evitar, avisamos na hora o que não combina com você.",
            "en": "And because there are items you need to avoid, we tell you right away what does not fit you.",
        },
        "mission": {
            "text": {
                "pt": "Achar rápido os produtos que combinam com as suas restrições.",
                "en": "Quickly find products that fit your restrictions.",
            },
            "metric": "compatible_saved",
            "metric_label": {"pt": "Compatíveis salvos", "en": "Compatible items saved"},
        },
    },
    "performance": {
        "name": {"pt": "O Performance", "en": "The Performance"},
        "focus": {"pt": "Proteína e composição para resultados", "en": "Protein and composition for results"},
        "color": "#0A5A5A",
        "default_highlight": {"pt": "Mais proteína", "en": "More protein"},
        "default_priorities": ["protein"],
        "resource": {
            "title": {"pt": "Proteína comparada", "en": "Protein compared"},
            "text": {
                "pt": "Compare a proteína dos produtos para escolher as melhores fontes.",
                "en": "Compare products' protein to choose the best sources.",
            },
        },
        "message": {
            "pt": "Você busca mais do que comer bem: quer escolhas que contribuam para seus resultados. Priorizamos proteína e composição alinhadas aos seus objetivos.",
            "en": "You want more than eating well: you want choices that support your results. We prioritize protein and composition aligned with your goals.",
        },
        "secondary_message": {
            "pt": "E, como proteína também importa para você, ela aparece em destaque em cada scan.",
            "en": "And because protein matters to you too, it appears in focus on every scan.",
        },
        "mission": {
            "text": {
                "pt": "Encontrar boas fontes de proteína, com nota alta, para a sua rotina.",
                "en": "Find good protein sources with high scores for your routine.",
            },
            "metric": "protein_per_scan",
            "metric_label": {"pt": "Proteína por scan", "en": "Protein per scan"},
        },
    },
    "investigator": {
        "name": {"pt": "O Investigador", "en": "The Investigator"},
        "focus": {"pt": "Ingredientes, aditivos e processamento", "en": "Ingredients, additives and processing"},
        "color": "#2A1A20",
        "default_highlight": {"pt": "Ingredientes", "en": "Ingredients"},
        "default_priorities": ["additives", "processing"],
        "resource": {
            "title": {"pt": "Aditivos explicados", "en": "Additives explained"},
            "text": {
                "pt": "Veja a explicação de cada aditivo e o nível de processamento do produto.",
                "en": "See the explanation of each additive and the product's processing level.",
            },
        },
        "message": {
            "pt": "Você quer saber o que tem dentro de cada produto. Explicamos ingredientes, aditivos e o grau de processamento em detalhes.",
            "en": "You want to know what is inside every product. We explain ingredients, additives and processing level in detail.",
        },
        "secondary_message": {
            "pt": "E, como você gosta de entender o rótulo, explicamos cada aditivo em detalhes.",
            "en": "And because you like to understand the label, we explain each additive in detail.",
        },
        "mission": {
            "text": {
                "pt": "Entender cada rótulo e escolher com informação, não com propaganda.",
                "en": "Understand every label and choose with information, not advertising.",
            },
            "metric": "labels_explored",
            "metric_label": {"pt": "Rótulos detalhados", "en": "Labels explored"},
        },
    },
    "transformer": {
        "name": {"pt": "O Transformador", "en": "The Transformer"},
        "focus": {"pt": "Mudar hábitos, uma troca de cada vez", "en": "Changing habits, one swap at a time"},
        "color": "#1C7A5C",
        "default_highlight": {"pt": "Passo a passo", "en": "Step by step"},
        "default_priorities": ["added_sugar", "calories"],
        "resource": {
            "title": {"pt": "Uma troca por semana", "en": "One swap a week"},
            "text": {
                "pt": "Receba uma sugestão de troca por semana para evoluir passo a passo.",
                "en": "Get one swap suggestion per week to progress step by step.",
            },
        },
        "message": {
            "pt": "Você está mudando sua alimentação passo a passo. Acompanhamos sua evolução e sugerimos trocas possíveis.",
            "en": "You are changing how you eat, step by step. We track your progress and suggest possible swaps.",
        },
        "secondary_message": {
            "pt": "E, como você está mudando hábitos, sugerimos uma troca de cada vez.",
            "en": "And because you are changing habits, we suggest one swap at a time.",
        },
        "mission": {
            "text": {
                "pt": "Construir novos hábitos, uma troca de cada vez, e celebrar cada avanço.",
                "en": "Build new habits one swap at a time and celebrate every step forward.",
            },
            "metric": "swaps_per_week",
            "metric_label": {"pt": "Trocas por semana", "en": "Swaps per week"},
        },
    },
    "conscious": {
        "name": {"pt": "O Consciente", "en": "The Conscious"},
        "focus": {"pt": "Equilíbrio e menos ultraprocessados", "en": "Balance and fewer ultra-processed foods"},
        "color": "#46C8AA",
        "default_highlight": {"pt": "Equilíbrio", "en": "Balance"},
        "default_priorities": ["processing", "added_sugar"],
        "resource": {
            "title": {"pt": "Nível de processamento", "en": "Processing level"},
            "text": {
                "pt": "Acompanhe o nível de processamento dos produtos que você escolhe.",
                "en": "Track the processing level of the products you choose.",
            },
        },
        "message": {
            "pt": "Você quer comer bem sem complicação: equilíbrio no prato e ingredientes de qualidade. Priorizamos alimentos menos processados e com boa composição.",
            "en": "You want to eat well without complications: balance on the plate and quality ingredients. We prioritize less processed foods with good composition.",
        },
        "secondary_message": {
            "pt": "E, como você também busca equilíbrio, avisamos quando um produto é alto em açúcar adicionado, sódio ou gordura saturada.",
            "en": "And because you also seek balance, we warn you when a product is high in added sugar, sodium or saturated fat.",
        },
        "mission": {
            "text": {
                "pt": "Montar uma rotina equilibrada, trocando ultraprocessados por opções simples e nutritivas.",
                "en": "Build a balanced routine by swapping ultra-processed foods for simple, nutritious options.",
            },
            "metric": "non_ultra_processed_share",
            "metric_label": {"pt": "% não ultraprocessados", "en": "% non-ultra-processed"},
        },
    },
}

SELECTIVE_MISSION_VARIANTS = {
    "blood_pressure_and_diabetes": {
        "text": {
            "pt": "Achar opções com menos sódio e menos açúcar adicionado no dia a dia.",
            "en": "Find options with less sodium and less added sugar for every day.",
        },
        "metric": "compatible_saved",
        "metric_label": {"pt": "Compatíveis salvos", "en": "Compatible items saved"},
    },
    "blood_pressure_only": {
        "text": {
            "pt": "Achar opções com menos sódio no dia a dia.",
            "en": "Find options with less sodium for every day.",
        },
        "metric": "compatible_saved",
        "metric_label": {"pt": "Compatíveis salvos", "en": "Compatible items saved"},
    },
    "diabetes_only": {
        "text": {
            "pt": "Achar opções com menos açúcar adicionado, sem complicação.",
            "en": "Find options with less added sugar, without complications.",
        },
        "metric": "compatible_saved",
        "metric_label": {"pt": "Compatíveis salvos", "en": "Compatible items saved"},
    },
}

INCOMPLETE_MESSAGE = {
    "pt": "Ainda sabemos pouco sobre você, então começamos pelo equilíbrio: priorizamos alimentos menos processados e com boa composição. Responda o quiz completo para ver sua análise.",
    "en": "We still know little about you, so we start with balance: we prioritize less processed foods with good composition. Answer the full quiz to see your analysis.",
}

GOALS = {
    "lose_weight": {
        "label": {"pt": "Emagrecer com saúde", "en": "Lose weight healthily"},
        "highlight": {"pt": "Emagrecer com saúde", "en": "Healthy weight loss"},
        "profile": "transformer",
        "theme": None,
        "goal_phrase": {"pt": "emagrecer com saúde", "en": "healthy weight loss"},
    },
    "muscle_gain": {
        "label": {"pt": "Ganhar massa muscular", "en": "Gain muscle mass"},
        "highlight": {"pt": "Ganho de massa", "en": "Muscle gain"},
        "profile": "performance",
        "theme": None,
        "goal_phrase": {"pt": "ganho de massa", "en": "muscle gain"},
    },
    "blood_pressure": {
        "label": {"pt": "Controlar a pressão", "en": "Manage blood pressure"},
        "highlight": {"pt": "Menos sódio", "en": "Less sodium"},
        "profile": "selective",
        "theme": "sodium",
        "goal_phrase": {"pt": "controlar a pressão", "en": "managing blood pressure"},
    },
    "diabetes": {
        "label": {"pt": "Controlar o diabetes", "en": "Manage diabetes"},
        "highlight": {"pt": "Menos açúcar", "en": "Less sugar"},
        "profile": "selective",
        "theme": "sugar",
        "goal_phrase": {"pt": "controlar o diabetes", "en": "managing diabetes"},
    },
    "find_fast": {
        "label": {"pt": "Achar rápido o que posso comer", "en": "Quickly find what I can eat"},
        "highlight": {"pt": "Achar o que posso comer", "en": "Find what I can eat"},
        "profile": "selective",
        "theme": None,
        "goal_phrase": {"pt": "achar rápido o que posso comer", "en": "quickly finding what you can eat"},
    },
    "less_ultra_processed": {
        "label": {"pt": "Comer menos ultraprocessados", "en": "Eat fewer ultra-processed foods"},
        "highlight": {"pt": "Menos ultraprocessados", "en": "Less ultra-processed food"},
        "profile": "conscious",
        "theme": "processing",
        "goal_phrase": {"pt": "comer menos ultraprocessados", "en": "eating fewer ultra-processed foods"},
    },
    "new_habits": {
        "label": {"pt": "Mudar hábitos aos poucos", "en": "Change habits gradually"},
        "highlight": {"pt": "Novos hábitos", "en": "New habits"},
        "profile": "transformer",
        "theme": None,
        "goal_phrase": {"pt": "mudar hábitos aos poucos", "en": "changing habits gradually"},
    },
}
GOAL_ORDER = list(GOALS.keys())

BEHAVIORS = {
    "price": {
        "label": {"pt": "Olho primeiro o preço", "en": "I look at the price first"},
        "highlight": {"pt": "Bom preço", "en": "Good price"},
        "profile": "conscious",
    },
    "ingredients": {
        "label": {"pt": "Leio os ingredientes e a tabela", "en": "I read the ingredients and the table"},
        "highlight": {"pt": "Lê cada rótulo", "en": "Reads every label"},
        "profile": "investigator",
    },
    "trusted_brands": {
        "label": {"pt": "Confio nas marcas que conheço", "en": "I trust brands I know"},
        "highlight": {"pt": "Marcas de confiança", "en": "Trusted brands"},
        "profile": "conscious",
    },
    "nutritionist": {
        "label": {"pt": "Sigo indicação de nutricionista", "en": "I follow my nutritionist's advice"},
        "highlight": {"pt": "Com nutricionista", "en": "With a nutritionist"},
        "profile": "p1_leader",
    },
    "impulse": {
        "label": {"pt": "Escolho no impulso", "en": "I choose on impulse"},
        "highlight": None,
        "profile": "transformer",
    },
}
BEHAVIOR_ORDER = list(BEHAVIORS.keys())

PRIORITIES = {
    "protein": {
        "label": {"pt": "Proteínas", "en": "Protein"},
        "highlight": {"pt": "Atenção às proteínas", "en": "Focus on protein"},
        "profile": "performance",
        "theme": None,
        "short": {"pt": "proteína", "en": "protein"},
        "plural": {"pt": "proteínas", "en": "protein"},
    },
    "added_sugar": {
        "label": {"pt": "Açúcar adicionado", "en": "Added sugar"},
        "highlight": {"pt": "De olho no açúcar", "en": "Watching sugar"},
        "profile": "conscious",
        "theme": "sugar",
        "short": {"pt": "açúcar", "en": "sugar"},
        "plural": {"pt": "açúcar", "en": "sugar"},
    },
    "sodium": {
        "label": {"pt": "Sódio", "en": "Sodium"},
        "highlight": {"pt": "De olho no sódio", "en": "Watching sodium"},
        "profile": "conscious",
        "theme": "sodium",
        "short": {"pt": "sódio", "en": "sodium"},
        "plural": {"pt": "sódio", "en": "sodium"},
    },
    "additives": {
        "label": {"pt": "Aditivos e conservantes", "en": "Additives and preservatives"},
        "highlight": {"pt": "Atenção aos aditivos", "en": "Watch the additives"},
        "profile": "investigator",
        "theme": None,
        "short": {"pt": "aditivos", "en": "additives"},
        "plural": {"pt": "aditivos", "en": "additives"},
    },
    "processing": {
        "label": {"pt": "Nível de processamento", "en": "Processing level"},
        "highlight": {"pt": "Atenção ao processamento", "en": "Watch the processing"},
        "profile": "investigator",
        "theme": "processing",
        "short": {"pt": "processamento", "en": "processing"},
        "plural": {"pt": "processamento", "en": "processing"},
    },
    "calories": {
        "label": {"pt": "Calorias", "en": "Calories"},
        "highlight": {"pt": "De olho nas calorias", "en": "Watching calories"},
        "profile": "transformer",
        "theme": None,
        "short": {"pt": "calorias", "en": "calories"},
        "plural": {"pt": "calorias", "en": "calories"},
    },
}
PRIORITY_ORDER = list(PRIORITIES.keys())

CONTEXTS = {
    "just_me": {
        "label": {"pt": "Só para mim", "en": "Just for me"},
        "highlight": None,
        "units": 0,
    },
    "partner": {
        "label": {"pt": "Para mim e meu parceiro(a)", "en": "For me and my partner"},
        "highlight": {"pt": "Compra a dois", "en": "Shopping for two"},
        "units": 2 * UNIT,
    },
    "family_kids": {
        "label": {"pt": "Para a família, com crianças", "en": "For the family, with kids"},
        "highlight": {"pt": "Família com crianças", "en": "Family with kids"},
        "units": 12 * UNIT,
    },
    "someone_restricted": {
        "label": {"pt": "Para alguém com restrição alimentar", "en": "For someone with a food restriction"},
        "highlight": {"pt": "Cuida de alguém", "en": "Caring for someone"},
        "units": 12 * UNIT,
    },
}
CONTEXT_ORDER = list(CONTEXTS.keys())

QUESTION_ORDER = ["goals", "behavior", "priorities", "restrictions", "context"]
QUESTION_TEXT = {
    "goals": {"pt": "O que você quer melhorar?", "en": "What do you want to improve?"},
    "behavior": {"pt": "Como você escolhe?", "en": "How do you choose?"},
    "priorities": {"pt": "O que mais te preocupa num rótulo?", "en": "What worries you most on a label?"},
    "restrictions": {"pt": "O que você precisa evitar?", "en": "What do you need to avoid?"},
    "context": {"pt": "Para quem você escolhe?", "en": "Who are you choosing for?"},
}
QUESTION_TYPE = {
    "goals": "multiple",
    "behavior": "single",
    "priorities": "multiple",
    "restrictions": "restrictions",
    "context": "single",
}

RESTRICTION_GROUPS = ["allergies", "intolerances", "preferences"]
RESTRICTION_GROUP_LABELS = {
    "allergies": {"pt": "Alergias", "en": "Allergies"},
    "intolerances": {"pt": "Intolerâncias", "en": "Intolerances"},
    "preferences": {"pt": "Preferências", "en": "Preferences"},
}
NONE_RESTRICTION_LABEL = {"pt": "Não tenho restrições", "en": "I have no restrictions"}

RESTRICTION_CODES = {
    "allergies": [
        "milk",
        "eggs",
        "peanuts",
        "nuts",
        "soybeans",
        "fish",
        "crustaceans",
        "molluscs",
        "sesame",
        "celery",
        "mustard",
        "lupin",
        "sulphites",
        "gluten",
    ],
    "intolerances": ["gluten", "lactose", "sulphites", "histamine", "caffeine", "fodmap"],
    "preferences": ["vegan", "vegetarian", "pescatarian", "gluten_free", "lactose_free", "halal", "kosher"],
}

RESTRICTION_LABELS = {
    "milk": {"pt": "leite", "en": "milk"},
    "eggs": {"pt": "ovos", "en": "eggs"},
    "peanuts": {"pt": "amendoim", "en": "peanuts"},
    "nuts": {"pt": "castanhas", "en": "nuts"},
    "soybeans": {"pt": "soja", "en": "soy"},
    "fish": {"pt": "peixe", "en": "fish"},
    "crustaceans": {"pt": "crustáceos", "en": "crustaceans"},
    "molluscs": {"pt": "moluscos", "en": "molluscs"},
    "sesame": {"pt": "gergelim", "en": "sesame"},
    "celery": {"pt": "aipo", "en": "celery"},
    "mustard": {"pt": "mostarda", "en": "mustard"},
    "lupin": {"pt": "tremoço", "en": "lupin"},
    "sulphites": {"pt": "sulfitos", "en": "sulphites"},
    "gluten": {"pt": "glúten", "en": "gluten"},
    "lactose": {"pt": "lactose", "en": "lactose"},
    "histamine": {"pt": "histamina", "en": "histamine"},
    "caffeine": {"pt": "cafeína", "en": "caffeine"},
    "fodmap": {"pt": "FODMAP", "en": "FODMAP"},
    "vegan": {"pt": "vegano", "en": "vegan"},
    "vegetarian": {"pt": "vegetariano", "en": "vegetarian"},
    "pescatarian": {"pt": "pescetariano", "en": "pescatarian"},
    "gluten_free": {"pt": "sem glúten", "en": "gluten-free"},
    "lactose_free": {"pt": "sem lactose", "en": "lactose-free"},
    "halal": {"pt": "halal", "en": "halal"},
    "kosher": {"pt": "kosher", "en": "kosher"},
}

RESTRICTION_ALIASES = {
    "allergies": {
        "milk": ["leite", "dairy", "laticínios", "laticinios"],
        "eggs": ["egg", "ovo", "ovos"],
        "peanuts": ["peanut", "amendoim"],
        "nuts": ["tree nuts", "castanhas", "castanha", "nozes"],
        "soybeans": ["soy", "soja"],
        "fish": ["peixe"],
        "crustaceans": ["crustacean", "crustáceos", "crustaceos", "marisco", "mariscos", "camarão", "camarao"],
        "molluscs": ["mollusks", "moluscos"],
        "sesame": ["sesame seeds", "gergelim"],
        "celery": ["aipo"],
        "mustard": ["mostarda"],
        "lupin": ["tremoço", "tremoco"],
        "sulphites": ["sulphite", "sulfitos", "sulfito", "sulphur dioxide", "sulphur-dioxide-and-sulphites"],
        "gluten": ["glúten", "trigo", "wheat"],
    },
    "intolerances": {
        "gluten": ["glúten", "trigo", "wheat"],
        "lactose": ["leite"],
        "sulphites": ["sulphite", "sulfitos", "sulfito"],
        "histamine": ["histamina"],
        "caffeine": ["cafeína", "cafeina"],
        "fodmap": ["fodmaps"],
    },
    "preferences": {
        "vegan": ["vegano", "vegana"],
        "vegetarian": ["vegetariano", "vegetariana"],
        "pescatarian": ["pescetarian", "pescetariano", "pescetariana"],
        "gluten_free": ["gluten free", "sem gluten", "sem glúten", "gluten-free"],
        "lactose_free": ["lactose free", "sem lactose", "lactose-free"],
        "halal": [],
        "kosher": [],
    },
}


def _alias_key(value: str) -> str:
    return re.sub(r"[\s_\-]+", " ", str(value or "").strip().lower())


def build_restriction_lookup() -> dict:
    """group -> {alias_key: canonical_code}."""
    lookup = {}
    for group in RESTRICTION_GROUPS:
        group_lookup = {}
        for code in RESTRICTION_CODES[group]:
            group_lookup[_alias_key(code)] = code
            for alias in RESTRICTION_ALIASES[group].get(code, []):
                group_lookup[_alias_key(alias)] = code
        lookup[group] = group_lookup
    return lookup


RESTRICTION_LOOKUP = build_restriction_lookup()


def restriction_label(code: str, language: str = "pt-BR") -> str:
    return pick(RESTRICTION_LABELS.get(code, {"pt": code, "en": code}), language)


def normalized_goals(goals) -> list[str]:
    return [goal for goal in GOAL_ORDER if goal in set(goals or [])]


def normalized_priorities(priorities) -> list[str]:
    return [priority for priority in PRIORITY_ORDER if priority in set(priorities or [])]


def questions_payload(language: str = "pt-BR") -> list[dict]:
    lang = normalize_language(language)
    questions = []
    for order, field in enumerate(QUESTION_ORDER, start=1):
        question = {
            "id": field,
            "code": field,
            "order": order,
            "type": QUESTION_TYPE[field],
            "text": pick(QUESTION_TEXT[field], lang),
        }
        if field == "goals":
            question["options"] = [{"id": key, "code": key, "label": pick(GOALS[key]["label"], lang)} for key in GOAL_ORDER]
        elif field == "behavior":
            question["options"] = [{"id": key, "code": key, "label": pick(BEHAVIORS[key]["label"], lang)} for key in BEHAVIOR_ORDER]
        elif field == "priorities":
            question["options"] = [{"id": key, "code": key, "label": pick(PRIORITIES[key]["label"], lang)} for key in PRIORITY_ORDER]
        elif field == "context":
            question["options"] = [{"id": key, "code": key, "label": pick(CONTEXTS[key]["label"], lang)} for key in CONTEXT_ORDER]
        elif field == "restrictions":
            question["groups"] = [
                {
                    "id": group,
                    "label": pick(RESTRICTION_GROUP_LABELS[group], lang),
                    "options": [
                        {"id": code, "code": code, "label": restriction_label(code, lang)}
                        for code in RESTRICTION_CODES[group]
                    ],
                }
                for group in RESTRICTION_GROUPS
            ]
            question["none_option"] = {"id": "none", "label": pick(NONE_RESTRICTION_LABEL, lang)}
        questions.append(question)
    return questions


def methodology_payload(language: str = "pt-BR") -> dict:
    lang = normalize_language(language)
    return {
        "version": PROFILES_VERSION,
        "profiles": [
            {
                "id": profile_id,
                "name": pick(PROFILES[profile_id]["name"], lang),
                "focus": pick(PROFILES[profile_id]["focus"], lang),
                "color": PROFILES[profile_id]["color"],
                "default_highlight": pick(PROFILES[profile_id]["default_highlight"], lang),
                "default_priorities": list(PROFILES[profile_id]["default_priorities"]),
                "resource": {
                    "title": pick(PROFILES[profile_id]["resource"]["title"], lang),
                    "text": pick(PROFILES[profile_id]["resource"]["text"], lang),
                },
                "message": pick(PROFILES[profile_id]["message"], lang),
                "secondary_message": pick(PROFILES[profile_id]["secondary_message"], lang),
                "mission": {
                    "text": pick(PROFILES[profile_id]["mission"]["text"], lang),
                    "metric": PROFILES[profile_id]["mission"]["metric"],
                    "metric_label": pick(PROFILES[profile_id]["mission"]["metric_label"], lang),
                },
            }
            for profile_id in PROFILE_IDS
        ],
        "questions": questions_payload(lang),
        "weights": {
            "unit": UNIT,
            "goals": GOAL_POINTS,
            "behavior": BEHAVIOR_POINTS,
            "priorities": PRIORITY_POINTS,
            "restriction_item": RESTRICTION_POINTS_PER_ITEM,
            "restriction_cap": RESTRICTION_POINT_CAP,
            "context": {key: value["units"] for key, value in CONTEXTS.items()},
            "goal_targets": {key: value["profile"] for key, value in GOALS.items()},
            "behavior_targets": {key: ("p1_leader" if value["profile"] == "p1_leader" else value["profile"]) for key, value in BEHAVIORS.items()},
            "priority_targets": {key: value["profile"] for key, value in PRIORITIES.items()},
        },
        "thresholds": {"secondary_percent": SECONDARY_THRESHOLD_PERCENT, "min_points": 3},
        "tiebreak_order": list(PROFILE_IDS),
        "highlights": {
            "goals": {key: pick(value["highlight"], lang) for key, value in GOALS.items() if value.get("highlight")},
            "behavior": {key: pick(value["highlight"], lang) for key, value in BEHAVIORS.items() if value.get("highlight")},
            "priorities": {key: pick(value["highlight"], lang) for key, value in PRIORITIES.items()},
            "context": {key: pick(value["highlight"], lang) for key, value in CONTEXTS.items() if value.get("highlight")},
            "defaults": {profile_id: pick(PROFILES[profile_id]["default_highlight"], lang) for profile_id in PROFILE_IDS},
            "themes": {"sugar": ["diabetes", "added_sugar"], "sodium": ["blood_pressure", "sodium"], "processing": ["less_ultra_processed", "processing"]},
        },
        "restrictions": {
            "groups": [
                {
                    "id": group,
                    "label": pick(RESTRICTION_GROUP_LABELS[group], lang),
                    "codes": [
                        {"id": code, "label": restriction_label(code, lang)} for code in RESTRICTION_CODES[group]
                    ],
                }
                for group in RESTRICTION_GROUPS
            ],
            "none_label": pick(NONE_RESTRICTION_LABEL, lang),
        },
        "incomplete_message": pick(INCOMPLETE_MESSAGE, lang),
        "selective_mission_variants": {
            key: {"text": pick(value["text"], lang), "metric": value["metric"], "metric_label": pick(value["metric_label"], lang)}
            for key, value in SELECTIVE_MISSION_VARIANTS.items()
        },
    }
