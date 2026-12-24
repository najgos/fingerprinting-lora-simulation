# Czeka na zgodę: etap 0

Do akceptacji: umowa etapu 0 w `.autopilot/contract/PLAN.md` (7 warunków E0.K1-E0.K7) oraz ustalenia dodane po kontroli planu:
1. Nagrania zmienione na komputerze (np. w Excelu) nie zastępują oryginałów na odbiorniku. Można je skasować albo dograć nowe.
2. Skopiowane pliki zapisują się same po 5 s. Kasowanie działa dopiero po bezpiecznym usunięciu dysku.
3. Wyciągnięcie kabla urządzenie rozpoznaje po 3 s ciszy na USB, bo żaden pin nie mierzy napięcia USB.
4. Na pliki jest ok. 6,4 MB: ok. 3500 punktów skanu po 5 ramek albo 45 h spaceru. Przy pełnej pamięci spacer kończy się sam i poprawnie, a skan nie zaczyna pomiaru, który się nie zmieści.

Pytania:
A. Czy zatwierdzasz etap 0 razem z tymi ustaleniami? (propozycja: tak)
B. Czy mogę dodatkowo kompilować też tutaj, w chmurze, przed wysłaniem do GitHub Actions? Wszystko pobiera się z GitHuba i PyPI, stron PlatformIO nie trzeba odblokowywać. GitHub Actions pozostaje miejscem oficjalnej kompilacji. (propozycja: tak)

Informacja: sprawdzanie przeszło 3 rundy kontroli. Ostatnia znalazła jedną lukę; jest poprawiona według wskazówki kontrolera i sprawdzona przez kierownika, bez czwartej rundy.
