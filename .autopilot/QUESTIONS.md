# Pytania czekające na odpowiedź

**Zatwierdzenie warunków etapu 3** (kontrakt 8, szkic w `contract/PLAN.md`, `contract/GOAL.md`, `contract/verify.py` i `DECISIONS.md`, "Stage 3"). Razem z nimi pokazany został wynik etapu 2 i obrazek 20 ekranów odbiornika.

Etap 3 to cały odbiornik na komputerze: trzy przyciski, menu, wybór plików, skan, oba przejścia, dysk USB, ostrzeżenia i ekrany jako obrazki 240 x 240.

Warunki:
1. Przyciski: jedno naciśnięcie działa raz, przytrzymanie przewija listy.
2. Pliki: jeden bierze sam, z kilku wybiera człowiek; zły plik jest odrzucony z powodem.
3. Cały skan trzema przyciskami, także po wyłączeniu w trakcie.
4. Oba przejścia trzema przyciskami.
5. Dysk USB, słaba bateria, pełna i zepsuta pamięć.
6. Ekrany: napisy całe i czytelne, strzałka i kropka we właściwym miejscu.
7. Zanik prądu w dowolnej chwili dnia nie gubi plików.
8. Pamięć z etapów 0-2 dalej działa.

Założenia przyjęte razem z warunkami, chyba że odpowiedź mówi inaczej:
- słaba bateria: poniżej 3,50 V,
- wszystkie przejścia mają jedną wspólną numerację (`walk-001.csv`, `walk-002.csv`...).

**Pytanie:** Czy zatwierdzasz warunki etapu 3 i budowę odbiornika według nich? Propozycja: tak.
