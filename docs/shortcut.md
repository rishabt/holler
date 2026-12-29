# The Shortcut

One person builds this once and shares the link. Everyone else opens the link,
pastes in their own URL and token, and is done.

In the Shortcuts app, tap **+** and name the shortcut **Run Agent**. The name is
what you say to Siri. Action names can differ slightly between iOS versions.

## Build it

1. **Text**: your URL, ending in `/say`. Follow it with **Set Variable**: `URL`.
2. **Text**: your token. Follow it with **Set Variable**: `Token`.
3. **Speak Text**: `What's the task?` Turn on *Wait Until Finished*.
4. **Dictate Text**: set *Stop Listening* to *After Pause*.
5. **Get Contents of URL**: the `URL` variable
   - Method: **POST**
   - Header: `Authorization` = `Bearer ` followed by the `Token` variable. Keep the space.
   - Request Body: **JSON**, with a Text field `text` = *Dictated Text*
6. **Set Variable**: `Response`.
7. **Get Dictionary Value**: `reply` in `Response`.
8. **Speak Text**: *Dictionary Value*. Turn on *Wait Until Finished*.

Test it here by saying "status". Then add the part that answers "Which repo?":

9. **Get Dictionary Value**: `ask` in `Response`.
10. **If** *Dictionary Value* **is** `yes`:
    1. **Get Dictionary Value**: `job_id` in `Response`, then **Set Variable**: `Job`.
    2. **Dictate Text**
    3. **Get Contents of URL**: same as step 5, with `text` = the new *Dictated Text* and a second Text field `job_id` = `Job`.
    4. **Get Dictionary Value**: `reply` in the new *Contents of URL*.
    5. **Speak Text**: that value.

## Use it

- Say "Hey Siri, run agent", or hold the AirPods stem and say "run agent".
- Run it once with the phone unlocked and allow the permission prompts. Then try it locked.
- To hear results in your AirPods, look for ntfy under **Settings > Notifications > Announce Notifications**.

## Share it

1. Duplicate the shortcut, and work on the copy.
2. **Clear your URL and token** from the two Text actions in the copy.
3. Open the copy's details, go to **Setup**, and add an import question for each Text action: "What's your Holler URL?" and "What's your Holler token?"
4. Share it with **Copy iCloud Link**.
5. Open the link on another device. Check that it asks both questions and that your own values aren't in it.
