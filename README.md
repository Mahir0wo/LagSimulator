# LagSimulator

Simule de la latence et de la perte de paquets UDP sur Windows, en ciblant uniquement les jeux (Discord / browser non affectés).

## Prérequis

- Windows (WinDivert)
- Python 3.10+
- **Lancer en tant qu'Administrateur**

```bash
pip install pydivert psutil
python lag_simulator.py
```

## Fonctionnalités

- Latence ajoutée (0–500 ms)
- Perte de paquets (0–30 %)
- Ciblage par preset (Fortnite, Valorant, CS2, Discord, etc.)
- Ciblage par processus (détection automatique des ports UDP)
- Ciblage par ports personnalisés
