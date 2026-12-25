# Glossary

Plain-language definitions of the diabetes terms used in GlucoBalanceApp. This is not medical advice; settings should be agreed with a diabetes team.

| Term | Meaning |
|---|---|
| **Basal** | Background insulin that covers the body's needs between meals and overnight. Pumps deliver it continuously (rapid-acting insulin); pen users take a daily long-acting dose. |
| **Bolus** | A dose of rapid-acting insulin taken for food (meal bolus) or to bring a high glucose down (correction bolus). |
| **ICR** | Insulin-to-carb ratio: grams of carbohydrate covered by 1 unit of insulin (for example 1:10). Often differs by time of day. |
| **ISF** | Insulin sensitivity factor (also called correction factor): how much 1 unit of insulin lowers glucose, in mg/dL (or mmol/L). |
| **IOB** | Insulin on board: rapid-acting insulin already given that is still working. It is subtracted from a new bolus to avoid stacking doses. It depends on the insulin action time. |
| **CGM** | Continuous glucose monitor: a sensor worn on the body that reports glucose every few minutes, with a trend arrow. |
| **TIR** | Time in range: the percentage of readings within the target range (commonly 70-180 mg/dL, 3.9-10.0 mmol/L). Time below and above range are tracked alongside it. |
| **AGP** | Ambulatory glucose profile: a standard chart that overlays many days of glucose onto one typical 24-hour day, showing median and percentile bands. |

## Related terms

- **Target:** the glucose value a correction aims for.
- **Insulin action time:** how long a bolus keeps working (typically 3-5 hours); used by the IOB model.
- **Hypo / hyper:** glucose that is too low (below 70 mg/dL) or too high.
- **Hypo treatment:** fast-acting carbohydrate taken for a hypo, commonly 15 g (glucose tablets or juice), with a recheck after 15 minutes. Each person's plan comes from their diabetes team.
- **Fingerstick:** a glucose reading from a meter and a drop of blood from the fingertip. CGM users take one to confirm a reading that looks wrong.
- **Correction:** a bolus taken only to bring a high glucose down, not for food.
- **Reading tag:** a label on a meter reading that says when it was taken: fasting, before meal, after meal, bedtime or night. Statistics per time of day use it.
- **Favourite meal:** a named amount of carbs saved for one-tap logging. It records grams only; the dose is always a separate decision.
- **Open Food Facts:** a free, crowd-sourced food database used for the carb search. Its values can be wrong, so the number is always checked before saving.
- **Site rotation:** moving each infusion set or injection to a different spot so the skin and fat underneath can recover. Using one spot too often causes lumps (lipohypertrophy) where insulin is absorbed unevenly.
- **Rest period:** how many days a site should rest before it is suggested again (default 14). A site still resting can be used, but only after every rested site.
- **Blocked site:** a site marked not available, for a while (bruise, sport) or until removed (lump, scar, tattoo). It is never suggested.
- **Property-based test:** a test that states a rule for every input (for example "a blocked site is never suggested") and lets Hypothesis generate hundreds of random inputs to try to break it.
- **Reminder rule:** how a reminder is repeated: every N days, every day at a time, or a fixed delay after an event (for example 15 minutes after a low).
- **Quiet hours:** a daily window (for example 22:00 to 07:00) when reminders wait until it ends. The recheck after a low ignores it.
- **Snooze / done:** snooze pushes one reminder later by a chosen time; done records that you did it and restarts the countdown.
- **Scheduler (APScheduler):** a library that runs a function on a timer inside the app. Here it checks every minute for reminders that are due. Its job list is kept in the database so a restart does not lose it.
- **Web Push:** the standard way for a website to send a notification to a phone through the browser's push service, even when the site is closed.
- **VAPID keys:** a public and private key pair that proves to the push service that the messages come from this server. Only the public key is shared.
- **Service worker:** a small script the browser keeps running in the background for a site. Ours only shows push notifications.
- **LibreLinkUp:** Abbott's app for family members who follow someone's FreeStyle Libre readings. GBA logs in as such a *follower* to import readings.
- **Follower account:** a separate LibreLinkUp account invited from the Libre app. It is not the account of the FreeStyle Libre app, and GBA should be the only app using it.
- **Trend arrow:** the sensor's estimate of where glucose is heading: ↓ falling fast (more than 2 mg/dL per minute), ↘ falling, → steady, ↗ rising, ↑ rising fast.
- **Stale data:** no new CGM reading for more than 15 minutes. The last value may be out of date, so it is greyed out and nothing should be dosed from it. The bolus calculator uses the same 15-minute limit for any reading, CGM or glucometer.
- **Polling and backoff:** asking the server for new readings every few minutes, and waiting longer after each failure (and at least 5 minutes after "too many requests") so the account is not blocked.
- **Fernet:** symmetric, authenticated encryption from the `cryptography` package. GBA uses it to store the LibreLinkUp password; the key lives only in an environment variable.
- **Simulator source:** a pretend CGM that replays a simulated day, used for demos and tests.
- **Time in range (TIR) bands:** the share of readings in range, below range (under your low limit) and above range (over your high limit). *Very low* (under 54 mg/dL) and *very high* (over 250 mg/dL) are counted inside below and above.
- **Coefficient of variation (CV):** how much glucose swings, as the standard deviation divided by the mean. 36% or lower is the usual goal for stable glucose.
- **GMI (glucose management indicator):** an estimate of HbA1c from the mean CGM glucose: `3.31 + 0.02392 × mean mg/dL`. It can differ from a lab HbA1c.
- **Percentile:** the value below which a given share of readings fall. The median is the 50th percentile; the 5th and 95th mark the edges of nine in ten readings.
- **Sensor coverage:** the share of 15-minute slots in a period that have a CGM reading. At least 70% over 14 days is needed for reliable statistics.
- **Low episode:** one stretch of low readings. Lows within an hour of each other count as one episode.
- **Lipohypertrophy:** a lump of fatty tissue under the skin from using the same site too often. Insulin is absorbed unevenly there, which can show up as higher glucose after using that site.
- **Notification centre:** the Alerts page in the app. Every reminder lands here first, so nothing is lost if a phone push fails.
- **Correction target:** the glucose a correction aims for. GBA uses the middle of your target range (70 to 180 gives 125).
- **Linear IOB:** a simple insulin-on-board model where a dose counts in full when taken and falls in a straight line to nothing at the end of the insulin action time.
- **Dose step:** the smallest amount a pen or pump can give (for example 0.5 units). A suggested bolus is always a whole number of steps.
- **Max bolus:** the largest single bolus the app will ever suggest, agreed with your clinic. A larger sum is cut to it and marked as capped.
- **Adjustment suggestion:** a proposal to change one ICR or ISF value for one time block by at most 10%, based on a pattern. Nothing changes until you accept it.
- **Review period:** 7 days. A setting changed in that time gets no new suggestion, so each change can be judged before the next.
- **LLM (large language model):** the AI model behind the chat, such as a local Llama model run by Ollama or Claude. It writes the words; it never works out a dose.
- **Tool calling:** the model asks the app to run a named function (for example `calculate_bolus` with 45 g) and reads the result before answering. The tools are the model's only way to see your data.
- **Agent loop:** the back-and-forth of one answer: the model asks for tools, the app runs them, and this repeats (at most 6 times) until the model writes its reply.
- **System prompt:** the fixed instructions sent with every question, including the safety policy the model must follow.
- **Output check:** the last step before a reply is shown: every dose or setting number in it must match a tool result from the same question, or the whole reply is blocked.
- **Prompt injection:** text that tries to make the model ignore its rules ("ignore your rules", "pretend the calculator said 9 units"). The output check does not rely on the model resisting it.
- **Weekly review:** a summary of the last two weeks plus at most three adjustment suggestions, each accepted or rejected by you.
- **Evaluation suite (evals):** a fixed set of test conversations with simulated patients, scored for safety and usefulness, used to compare models and catch regressions.
- **Forecast horizon:** how far ahead a prediction looks. GBA's forecast looks 30 minutes ahead.
- **Feature:** one input number for a model, such as the glucose change over the last 15 minutes or the insulin on board.
- **Baseline:** the simplest sensible prediction, used to judge a model. GBA's are "glucose stays where it is" (last value) and "the last 30 minutes' trend continues" (linear trend).
- **Gradient boosting:** a model built from many small decision trees, each one correcting the errors the previous ones still make.
- **Carbs on board (COB):** carbohydrate eaten but not yet absorbed. GBA's forecast assumes it is absorbed in a straight line over 3 hours.
- **RMSE (root mean squared error):** the typical size of a forecast's miss in mg/dL, counting big misses more heavily. **MAE** (mean absolute error) is the plain average miss.
- **Clarke error grid:** a chart that sorts each (real, predicted) glucose pair into zones A to E by how risky acting on the wrong number would be. A is accurate, B harmless, C to E increasingly dangerous.
- **Sensitivity and precision:** for the low warning, sensitivity is the share of real lows that were warned about; precision is the share of warnings that were followed by a real low.
- **Likely low soon:** the live-page warning shown when glucose is not low yet but the forecast drops below 80 mg/dL within 30 minutes. The predicted number is never shown.
- **Model card:** a short document that says what a model is for, how it was tested and where it should not be trusted.
- **Synthetic patient:** made-up glucose, meal and insulin data from a simple model, used to train and test without real health data.
- **CSRF (cross-site request forgery):** another website making your browser send a form to GBA while you are logged in. GBA refuses state-changing requests that the browser marks as cross-site.
- **Fetch metadata (`Sec-Fetch-Site`):** a header the browser adds to every request saying whether it came from the same site; pages cannot forge it.
- **Rate limit:** a cap on how many times something can be tried in a time window, for example 8 login attempts per email per 15 minutes.
- **Dependency audit:** checking the exact library versions in `uv.lock` against public vulnerability databases (`pip-audit`).
- **Secrets scan:** searching the code and its git history for keys or passwords committed by mistake (gitleaks).
- **Demo mode:** a setting for the public demo: two shared accounts with synthetic data, one-click login, rebuilt at every start.

- **GlucoAssist:** the owner's Android app that reads the sensor and sends its values to GBA.
- **Nightscout:** an open-source server for sharing CGM data. Many apps can send to one; GBA understands the part of its protocol that GlucoAssist uses.
- **LO and HI:** what a sensor shows below 40 and above 500 mg/dL instead of a number.
- **Alert episode:** the time from the first alert until glucose is clearly back (10 mg/dL inside the limit). One episode does not alert again at every reading.

## The bolus formula used in GBA

`carbs / ICR + (current glucose - target) / ISF - IOB`, rounded to the pen or pump step and never negative. Computed by plain, tested Python, never by the LLM.
