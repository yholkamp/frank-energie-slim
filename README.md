# Frank Energie Slim integratie

Deze integratie biedt een eenvoudige koppeling met Frank Energie om de gegevens van 'Slim Handelen' uit te lezen. Overige data, zoals de huidige energieprijzen, je maandkosten en dergelijke worden niet uitgelezen.
Op termijn komen hopelijk de functies van deze plugin ook terecht in een van de algemene Frank Energie-integraties, zodat alle gegevens van Frank Energie in één keer ingeladen kunnen worden.

Houd er rekening mee dat ook deze integratie werkt op basis van de API zoals die door de mobiele app van Frank Energie gebruikt wordt, updates van de app kunnen deze plugin verstoren.

## Installatie

[![Add to HACS](https://img.shields.io/badge/HACS-Add%20this%20repository-blue?style=for-the-badge&logo=home-assistant)](https://my.home-assistant.io/redirect/hacs_repository/?owner=yholkamp&repository=frank-energie-slim&category=integration)

* Zorg voor een installatie van [Home Assistant](https://www.home-assistant.io/) met [HACS](https://hacs.xyz/).
* Toevoegen van de repository in HACS
  * Gebruik bovenstaande knop,
  * of voeg in HACS deze repository toe als 'custom repository',
  * of download een release en voeg de map uit 'custom_components' toe aan je eigen 'custom_components' folder.

* Herstart vervolgens Home Assistant
* Voeg de integratie toe zoals je gewend bent via Instellingen, Apparaten en Diensten, Toevoegen en zoek op "Frank Energie Slim Handelen".
* Vul hier je Frank Energie gebruikersnaam en wachtwoord in en sla op.
  * Krijg je een fout en kloppen je gegevens? Het kan zijn dat je je wachtwoord opnieuw in moet stellen, gebruik bijvoorbeeld een losse telefoon om opnieuw in te loggen in de Frank-app. Hierna is de API mogelijk wel bruikbaar.

## Apparaten

Standaard voegt dit component minimaal 2 apparaten toe: één per batterij-set die je aan Frank Energie hebt gekoppeld en één 'totaal' apparaat met de totale waarden van alle batterijen. 
De meeste gebruikers zullen maar een batterij hebben maar wanneer je bijvoorbeeld 2 Sessy batterijen hebt dan kun je het totaal-apparaat gebruiken.

## Koppeling met Onbalansmarkt.com

Wil je jouw resultaten niet alleen zelf zien maar ook delen en vergelijken met andere systemen ? Volg dan de volgende stappen:

* Zorg eerst voor een afgeronde installatie van deze plugin en een account op [Onbalansmarkt.com](https://onbalansmarkt.com/).
* Voeg de volgende configuratie toe aan je Home Assistant `configuration.yaml` configuratiebestand: 


      rest_command:
        trigger_frank_energie_slim_onbalansmarkt:
          url: "https://onbalansmarkt.com/api/live"
          headers:
            Authorization: "Bearer VERVANG_DIT_DOOR_JOUW_APIKEY"
          method: POST
          payload: >
            {
                "timestamp": "{{ states('sensor.frank_slim_total_last_update') }}",
                "batteryResult": "{{ states('sensor.frank_slim_nettoresultaat_total') }}",
                "batteryResultTotal": "{{ states('sensor.frank_slim_trading_result_total') }}",
                "batteryCharge": "{{ states('sensor.frank_slim_average_soc') }}",
                "mode": "{{ states('sensor.frank_slim_total_last_mode') }}",
                "batteryResultEpex": "{{ states('sensor.frank_slim_epex_total') }}",
                "batteryResultImbalance": "{{ states('sensor.frank_slim_brutoresultaat_total') }}",
                "batteryResultCustom": "{{ states('sensor.frank_slim_frankslim_total') }}",
                "batteryResultAccounting": "{{ states('sensor.frank_slim_frank_result_total') }}",
                "batteryResultCongestion": "{{ states('sensor.frank_slim_congestion_compensation_total') }}",
                "batterySavings": "{{ states('sensor.frank_slim_savings_total') }}",
                "chargedToday": "{{ states('sensor.frank_slim_charged_total') }}",
                "dischargedToday": "{{ states('sensor.frank_slim_discharged_total') }}",
                "gridCongestionActive": "{{ states('binary_sensor.frank_slim_grid_congestion_active_total') }}",
                "chargerResult": null,
                "solarResult": null
            }
          content_type: "application/json"

* `batteryResult` is het handelsresultaat plus de besparing en de netcongestievergoeding van vandaag. Het resultaat zoals Frank het verrekent (inclusief EPEX-correctie en Frank Slim) gaat mee als `batteryResultAccounting`.
* Heb je al een oudere versie van dit script in gebruik? Die blijft werken: de sensoren in het script leveren nu de waarden die Onbalansmarkt.com verwacht. Wil je ook de netcongestievergoeding, besparing en geladen/ontladen kWh delen? Voeg dan de regels vanaf `batteryResultAccounting` toe aan je script.
* **Herstart Home Assistant of herlaad de configuratie.** Zonder deze actie kun je het RESTful command niet selecteren bij de volgende stappen.
* Maak een nieuwe 'Automation' aan via Instellingen - Automatiseringen en Scenes.
  * Kies als 'Wanneer' het type 'Entiteit', vervolgens 'Status' en kies de "Totaal batterijen laatste update" sensor.
  * Voeg een resultaat toe van type `RESTful Command: trigger_frank_energie_slim_onbalansmarkt` (als je begint met typen dan vult Home Assistant dit aan).
  * Sla de automation op.
* Ga ter controle naar 'Ontwikkelhulpmiddelen', 'Acties' en kies in de dropdown `RESTful Command: trigger_frank_energie_slim_onbalansmarkt`. Kies 'Actie uitvoeren' om je actuele data naar Onbalansmarkt.com te sturen.
  * Krijg je iets anders te zien dan `status: 200`? Mogelijk staat er een foutmelding met een toelichting in het antwoord van de server.

## Entiteiten

Daarnaast voegt de koppeling meerdere entiteiten toe, als eerst worden de volgende per gekoppelde batterij toegevoegd: 

* sensor.frank_slim_{batteryId}_brutoresultaat - handelsresultaat van vandaag, zonder EPEX-correctie en Frank Slim.
* sensor.frank_slim_{batteryId}_epex
* sensor.frank_slim_{batteryId}_frankslim
* sensor.frank_slim_{batteryId}_handelsresultaat
* sensor.frank_slim_{batteryId}_nettoresultaat - batterijresultaat van vandaag: handelsresultaat + besparing + netcongestievergoeding.
* sensor.frank_slim_{batteryId}_soc
* sensor.frank_slim_{batteryId}_trading_result
* sensor.frank_slim_{batteryId}_mode
* sensor.frank_slim_{batteryId}_frank_result - resultaat van vandaag zoals Frank het verrekent, inclusief EPEX-correctie en Frank Slim.
* sensor.frank_slim_{batteryId}_congestion_compensation - netcongestievergoeding van vandaag, met attribuut `provisional` zolang het bedrag nog voorlopig is.
* sensor.frank_slim_{batteryId}_savings, sensor.frank_slim_{batteryId}_bonus, sensor.frank_slim_{batteryId}_discount_invoice
* sensor.frank_slim_{batteryId}_charged en sensor.frank_slim_{batteryId}_discharged - geladen en ontladen kWh van vandaag volgens Frank.
* sensor.frank_slim_{batteryId}_grid_congestion_status - de netcongestiestatus zoals Frank die rapporteert.
* binary_sensor.frank_slim_{batteryId}_grid_congestion_active - aan wanneer het meest recente kwartier onder netcongestie viel.
* binary_sensor.frank_slim_{batteryId}_congestion_steering_enabled - of netcongestiesturing voor de batterij aan staat.

Daarnaast worden deze sensoren toegevoegd voor een gemiddelde (voor state of charge) of de som van de batterijresultaten:

* sensor.frank_slim_average_soc
* sensor.frank_slim_epex_total
* sensor.frank_slim_frankslim_total
* sensor.frank_slim_handelsresultaat_total
* sensor.frank_slim_brutoresultaat_total
* sensor.frank_slim_nettoresultaat_total
* sensor.frank_slim_total_last_mode
* sensor.frank_slim_trading_result_total
* sensor.frank_slim_total_last_update - datum en tijd van de laatste status update zoals getoond in de app.
* sensor.frank_slim_frank_result_total, sensor.frank_slim_congestion_compensation_total, sensor.frank_slim_savings_total, sensor.frank_slim_bonus_total, sensor.frank_slim_discount_invoice_total, sensor.frank_slim_charged_total, sensor.frank_slim_discharged_total
* binary_sensor.frank_slim_grid_congestion_active_total - aan wanneer een van de batterijen onder netcongestie valt.

### Resultaten van eerdere dagen

De netcongestievergoeding blijft voorlopig tot ruim na het einde van de maand. Daarom houdt de koppeling de resultaten van de huidige maand bij, en van de vorige maand zolang die nog niet definitief is. Deze gegevens worden elk uur ververst; dagen die definitief zijn worden niet opnieuw opgehaald. Per batterij en voor het totaal-apparaat:

* sensor.frank_slim_{batteryId}_yesterday_battery_result - batterijresultaat van gisteren, met de volledige uitsplitsing als attributen.
* sensor.frank_slim_{batteryId}_yesterday_congestion_compensation - netcongestievergoeding van gisteren, met attribuut `provisional`.
* sensor.frank_slim_{batteryId}_congestion_compensation_month - netcongestievergoeding van deze maand, met de vorige maand als attribuut.
* sensor.frank_slim_{batteryId}_recent_days - het aantal dagen dat nog niet definitief is. Het attribuut `days` bevat per dag de uitsplitsing.

De velden per dag hebben dezelfde namen als de dagresultaten-API van Onbalansmarkt.com (`batteryResult`, `batteryTradeResult`, `batteryResultCongestion`, `batterySavings`, `chargedToday`, `finalized`, ...). `finalized` is pas `true` als Frank de dag definitief heeft gemaakt en de netcongestievergoeding niet meer voorlopig is.

## Testing

To execute the tests:

    python3 -m unittest discover tests


## License

MIT License
