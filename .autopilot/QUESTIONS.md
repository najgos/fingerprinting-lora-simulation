# Do zatwierdzenia: warunki etapu 5 (umowa 10), ostatniego

Warunki: „Stage 5” w `.autopilot/contract/PLAN.md`, szczegóły: „Stage 5” w `.autopilot/DECISIONS.md`, skrypt: `.autopilot/contract/verify.py`. Trzy rundy oceny za nami; ostatnia uwaga wprowadzona dokładnie według recenzenta.

Wynik etapu 4: 38/38 warunków, 983 testy, ocena całości bez błędów blokujących.

Jedna zgoda obejmuje dwie rzeczy.

1. Budowę etapu 5 według dziewięciu warunków: próby radia (jedna i dwie płytki), ekranu i przycisków; sześć plików do wgrania; wykrywanie radia, które nic nie wysyła; instrukcja `firmware/README.md`; dwie linijki do zmiany (napięcie zegara, obrót ekranu).
   Dwa dawne warunki się zmieniają: E4.K6 (dopuszczał dokładnie trzy pliki) i E0.K1 (nie dopuszczał żadnej zmiany poza `firmware/`).
2. Trzy poprawki tekstu poza `firmware/`, dokładnie takie (`APPROVED` w `verify.py`):
   - `README.md`, początek: „The firmware of the radio boards is in the folder firmware/; nobody has tried it on real boards yet. For practice there is a virtual receiver.”
   - `README.md`, „In the field”: „**Nobody has tried the firmware on real devices yet.** Firmware is the program that runs on the transmitters and on the receiver. It is in the folder firmware/, with instructions for flashing it and for the first start. Without the devices you can practise with a simulated receiver. docs/device-files.md describes the files and radio frames of the devices exactly.”
   - `docs/device-files.md`: „**The firmware is in the folder firmware/**, for the stations and for the receiver. Nobody has tried it on real devices yet. `field simulate-scan` and `field simulate-walk` write the recordings of a virtual receiver, …” (dalej bez zmian)

Odpowiedzi: „zatwierdzam” (obie rzeczy) / „zatwierdzam bez poprawek tekstu” / co zmienić. Propozycja: „zatwierdzam”.
