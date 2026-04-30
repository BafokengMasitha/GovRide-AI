"""GIS service data — district terrain profiles and centroids for Lesotho."""

DISTRICT_TERRAIN_PROFILES = {
    "maseru":         {"elevation_factor":0.05,"road_factor":0.10,"description":"Urban/peri-urban flat terrain"},
    "berea":          {"elevation_factor":0.25,"road_factor":0.30,"description":"Central hills, mixed roads"},
    "leribe":         {"elevation_factor":0.20,"road_factor":0.25,"description":"Northern lowlands"},
    "mafeteng":       {"elevation_factor":0.18,"road_factor":0.22,"description":"Southern lowlands"},
    "mohale's hoek":  {"elevation_factor":0.40,"road_factor":0.45,"description":"Southern highlands foothills"},
    "quthing":        {"elevation_factor":0.52,"road_factor":0.55,"description":"Steep mountain terrain"},
    "qacha's nek":    {"elevation_factor":0.62,"road_factor":0.65,"description":"Extreme mountain, remote"},
    "mokhotlong":     {"elevation_factor":0.65,"road_factor":0.70,"description":"High altitude, extreme terrain"},
    "thaba-tseka":    {"elevation_factor":0.60,"road_factor":0.62,"description":"Central mountain, serious off-road"},
    "butha-buthe":    {"elevation_factor":0.35,"road_factor":0.40,"description":"Northern foothills"},
}

DISTRICT_CENTROIDS = {
    "maseru":         (-29.3167, 27.4833),
    "berea":          (-29.1550, 27.7580),
    "leribe":         (-28.8775, 28.0378),
    "mafeteng":       (-29.8160, 27.2430),
    "mohale's hoek":  (-30.1500, 27.4720),
    "quthing":        (-30.3990, 27.7080),
    "qacha's nek":    (-30.1110, 28.6820),
    "mokhotlong":     (-29.2570, 29.0650),
    "thaba-tseka":    (-29.5230, 28.6120),
    "butha-buthe":    (-28.7620, 28.2460),
}