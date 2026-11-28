(() => {
    const controls = [...document.querySelectorAll("[data-auction-audio-control]")];


    const supported = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
    let enabled = false;

    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const bidFields = document.querySelectorAll(
        ".auction-room-bid-form input[name='price_per_kg'], .seller-auction-bid-form input[name='amount_per_kg']"
    );

    const turnForms = [...document.querySelectorAll(".auction-room-bid-form[data-voice-turn-url], .seller-auction-bid-form[data-voice-turn-url]")];
    const csrfFor = (form) => form.querySelector("[name=csrfmiddlewaretoken]")?.value || "";

    async function requestTurn(form, action = "status") {
        if (!form?.dataset.voiceTurnUrl) return null;
        const options = {cache: "no-store", headers: {"X-Requested-With": "XMLHttpRequest"}};
        if (action !== "status") {
            options.method = "POST";
            options.headers["Content-Type"] = "application/x-www-form-urlencoded;charset=UTF-8";
            options.headers["X-CSRFToken"] = csrfFor(form);
            options.body = new URLSearchParams({action}).toString();
        }
        const response = await fetch(form.dataset.voiceTurnUrl, options);
        return {response, payload: await response.json()};
    }

    function renderTurnState(form, state) {
        if (!state) return;
        const someoneElse = state.locked && !state.mine;
        form.querySelectorAll("button[type='submit']").forEach((button) => { button.disabled = someoneElse; });
        const mic = form.querySelector(".auction-voice-bid-button");
        if (mic) mic.disabled = someoneElse;
        const status = form.querySelector(".auction-voice-bid-status");
        if (status && !status.dataset.listening) {
            status.textContent = someoneElse
                ? `Another bidder has the microphone. Your turn is available in about ${state.seconds_remaining || 1} seconds.`
                : state.mine
                    ? "You have the microphone. Speak and submit your bid before your 25 second turn expires."
                    : "Microphone available. The first bidder to press gets up to 25 seconds to speak and submit.";
        }
    }

    async function refreshTurnStates() {
        await Promise.all(turnForms.map(async (form) => {
            try {
                const result = await requestTurn(form);
                if (result?.response.ok) renderTurnState(form, result.payload);
            } catch (_error) { /* Keep the last known turn status if the network pauses. */ }
        }));
    }

    if (turnForms.length) {
        refreshTurnStates();
        window.setInterval(refreshTurnStates, 1500);
    }

    if (!Recognition) {
        document.querySelectorAll(".auction-room-bid-form, .seller-auction-bid-form").forEach((form) => {
            const note = document.createElement("p");
            note.className = "auction-voice-bid-unavailable";
            note.textContent = "Voice bid input is not supported by this browser. You can type your bid amount.";
            form.appendChild(note);
        });
    }

    function parseNumberWords(text) {
        const small = {zero: 0, oh: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19};
        const tens = {twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90};
        const words = text.toLowerCase().replace(/[^a-z0-9. ]/g, " ").split(/\s+/).filter(Boolean);
        const ignored = new Set(["rupee", "rupees", "inr", "rs", "per", "kilogram", "kilo", "kg", "bid", "price", "offer", "at", "is", "for", "my"]);
        const tokens = words.filter((word) => !ignored.has(word));
        const pointAt = tokens.indexOf("point") >= 0 ? tokens.indexOf("point") : tokens.indexOf("dot");
        const wholeTokens = pointAt >= 0 ? tokens.slice(0, pointAt) : tokens;
        const decimalTokens = pointAt >= 0 ? tokens.slice(pointAt + 1) : [];
        let total = 0;
        let current = 0;
        for (const token of wholeTokens) {
            if (/^\d+$/.test(token)) { current += Number(token); continue; }
            if (Object.hasOwn(small, token)) { current += small[token]; continue; }
            if (Object.hasOwn(tens, token)) { current += tens[token]; continue; }
            if (token === "hundred") { current = (current || 1) * 100; continue; }
            if (token === "thousand" || token === "thousands") { total += (current || 1) * 1000; current = 0; continue; }
            if (token === "lakh" || token === "lac") { total += (current || 1) * 100000; current = 0; }
        }
        let amount = total + current;
        if (decimalTokens.length) {
            const decimals = decimalTokens.map((token) => /^\d+$/.test(token) ? token : Object.hasOwn(small, token) ? String(small[token]) : "").join("");
            if (decimals) amount += Number(`0.${decimals}`);
        }
        return Number.isFinite(amount) && amount > 0 ? Math.round(amount * 100) / 100 : null;
    }

    function spokenAmount(transcript) {
        const numeric = transcript.match(/(?:^|\s)(\d[\d,]*(?:\.\d+)?)(?=\s|$)/);
        if (numeric) {
            const amount = Number(numeric[1].replace(/,/g, ""));
            if (Number.isFinite(amount) && amount > 0) return amount;
        }
        return parseNumberWords(transcript);
    }

    bidFields.forEach((input) => {
        if (!Recognition) return;
        const row = document.createElement("div");
        row.className = "auction-voice-bid-entry";
        const button = document.createElement("button");
        button.type = "button";
        button.className = "auction-voice-bid-button";
        button.textContent = "🎙 Speak bid amount";
        const status = document.createElement("span");
        status.className = "auction-voice-bid-status";
        status.setAttribute("aria-live", "polite");
        status.textContent = "Tap Speak and say the bid amount. You can also type it.";
        row.append(button, status);
        const label = input.closest("label");
        if (label) label.insertAdjacentElement("afterend", row);

        const recognition = new Recognition();
        recognition.lang = "en-IN";
        recognition.continuous = false;
        recognition.interimResults = false;
        let listening = false;
        let recognized = false;
        let renewalTimer = null;
        button.addEventListener("click", () => {
            if (listening) {
                recognition.stop();
                return;
            }
            if (!window.isSecureContext) {
                status.textContent = "Voice input needs a secure connection (HTTPS or localhost). You can type your bid instead.";
                return;
            }
            const form = input.closest("form");
            const beginListening = () => {
                try {
                    recognized = false;
                    recognition.start();
                } catch (_error) {
                    status.textContent = "Could not start listening. Check this site's microphone permission and try again, or type your bid.";
                    if (form?.dataset.voiceTurnUrl) requestTurn(form, "release").then(refreshTurnStates).catch(() => {});
                }
            };
            if (!form?.dataset.voiceTurnUrl) return beginListening();
            requestTurn(form, "claim").then(({response, payload}) => {
                if (!response.ok) {
                    renderTurnState(form, payload);
                    status.textContent = payload.message || "Another bidder currently has the microphone. Wait for your turn.";
                    return;
                }
                renderTurnState(form, payload);
                beginListening();
            }).catch(() => {
                status.textContent = "Could not reserve the microphone. Check your connection and try again.";
            });
        });
        recognition.onstart = () => {
            listening = true;
            button.textContent = "Stop listening";
            status.textContent = "Listening. Say the amount clearly, for example: two hundred and fifty.";
            status.dataset.listening = "true";
            const form = input.closest("form");
            if (form?.dataset.voiceTurnUrl) {
                renewalTimer = window.setInterval(() => requestTurn(form, "claim").catch(() => {}), 10000);
            }
        };
        recognition.onresult = (event) => {
            const transcript = event.results[0][0].transcript;
            const amount = spokenAmount(transcript);
            if (amount === null) {
                status.textContent = `I heard “${transcript}” but could not read the amount. Try saying the number again.`;
                return;
            }
            input.value = amount.toFixed(2);
            input.dispatchEvent(new Event("input", {bubbles: true}));
            input.dispatchEvent(new Event("change", {bubbles: true}));
            status.textContent = `Recognized INR ${amount.toLocaleString("en-IN", {maximumFractionDigits: 2})}/kg. Check it, then press the bid button.`;
            recognized = true;
        };
        recognition.onerror = (event) => {
            const messages = {
                "not-allowed": "Microphone access is blocked. Allow it in your browser's site settings, then try again.",
                "service-not-allowed": "Browser speech recognition is unavailable. You can type your bid.",
                "audio-capture": "No working microphone was found. Check your device or type your bid.",
                "no-speech": "No speech was detected. Tap Speak and try again in a quieter place.",
                "network": "Speech recognition needs an internet connection. Check your connection or type your bid.",
                "language-not-supported": "English (India) speech recognition is unavailable in this browser. You can type your bid."
            };
            status.textContent = messages[event.error] || "Voice input stopped. Check microphone permission or type your bid.";
        };
        recognition.onend = () => {
            listening = false;
            button.textContent = "Speak bid amount";
            status.dataset.listening = "";
            if (renewalTimer) window.clearInterval(renewalTimer);
            renewalTimer = null;
            const form = input.closest("form");
            if (form?.dataset.voiceTurnUrl && !recognized) {
                requestTurn(form, "release").then(refreshTurnStates).catch(() => {});
            } else if (form?.dataset.voiceTurnUrl) {
                refreshTurnStates();
            }
        };
    });

    controls.forEach((control) => {
        const button = control.querySelector("[data-auction-audio-toggle]");
        const status = control.querySelector("[data-auction-audio-status]");
        if (!button || !status) return;
        if (!supported) {
            button.disabled = true;
            status.textContent = "Spoken bid calls are not supported by this browser.";
            return;
        }

        button.addEventListener("click", () => {
            enabled = !enabled;
            button.setAttribute("aria-pressed", String(enabled));
            button.textContent = enabled ? "Mute auctioneer voice" : "Start auctioneer voice";
            status.textContent = enabled ? "Auctioneer voice is on. Waiting for the next bid." : "Voice is off";
            if (enabled) speak("Auctioneer voice is on. Waiting for the next bid.");
            else window.speechSynthesis.cancel();
        });
    });

    function speak(text) {
        if (!enabled || !supported || !text) return;
        const announcement = new SpeechSynthesisUtterance(text);
        announcement.lang = "en-IN";
        announcement.rate = 1.02;
        announcement.pitch = 1;
        const voices = window.speechSynthesis.getVoices();
        const indianEnglishVoice = voices.find((voice) => voice.lang.toLowerCase() === "en-in");
        if (indianEnglishVoice) announcement.voice = indianEnglishVoice;
        window.speechSynthesis.speak(announcement);
    }

    window.addEventListener("sempulam:auction-bid", (event) => {
        const text = event.detail && event.detail.text;
        const callout = document.querySelector("[data-auction-last-call]");
        if (callout && text) {
            const time = new Intl.DateTimeFormat("en-IN", {timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit"}).format(new Date());
            callout.textContent = `${time} IST · ${text}`;
        }
        speak(text);
    });
})();
