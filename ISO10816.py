def evaluate_health(group, foundation, velocity):
    limits = {
        1: {'Rigid': [1.8, 2.8, 4.5], 'Flexible': [2.3, 3.5, 5.6]},
        2: {'Rigid': [1.8, 2.8, 4.5], 'Flexible': [2.3, 3.5, 5.6]},
        3: {'Rigid': [1.4, 2.3, 3.5], 'Flexible': [1.8, 2.8, 4.5]},
        4: {'Rigid': [1.4, 2.3, 3.5], 'Flexible': [1.8, 2.8, 4.5]},
    }
    a, b, c = limits[group][foundation]

    if velocity <= a: return "A", 100
    elif velocity <= b: return "B", 80
    elif velocity <= c: return "C", 50
    else: return "D", 20
