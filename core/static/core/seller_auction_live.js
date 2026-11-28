(() => {
    const config = document.querySelector(".seller-auction-live-data[data-auction-id]");
    if (!config) return;

    const money = (amount) => Number(amount).toLocaleString("en-IN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });

    function quickButtons(minimum, increment) {
        const container = document.querySelector("[data-quick-bid-buttons]");
        const input = document.querySelector("[data-auction-bid-input]");
        const minimumText = document.querySelector("[data-minimum-next]");
        if (!container || !input) return;
        const base = Number(minimum);
        const step = Number(increment);
        input.min = base.toFixed(2);
        input.dataset.minimumNext = base.toFixed(2);
        if (input.value && Number(input.value) < base) input.value = "";
        if (minimumText) minimumText.textContent = money(base);
        const signature = String(base) + ":" + String(step);
        if (container.dataset.signature === signature) return;
        container.dataset.signature = signature;
        container.replaceChildren();
        [0, 1, 2].forEach((multiple) => {
            const amount = base + step * multiple;
            const button = document.createElement("button");
            button.type = "button";
            button.className = "seller-auction-quick-bid";
            button.textContent = "INR " + money(amount) + "/kg";
            button.addEventListener("click", () => {
                input.value = amount.toFixed(2);
                input.dispatchEvent(new Event("input", {bubbles: true}));
                input.dispatchEvent(new Event("change", {bubbles: true}));
            });
            container.append(button);
        });
        const form = input.closest("form");
        if (form && !form.dataset.manualBidValidationReady) {
            form.dataset.manualBidValidationReady = "true";
            input.addEventListener("input", () => input.setCustomValidity(""));
            form.addEventListener("submit", (event) => {
                const amount = Number(input.value);
                const currentMinimum = Number(input.dataset.minimumNext || input.min);
                if (!Number.isFinite(amount) || amount < currentMinimum) {
                    event.preventDefault();
                    input.setCustomValidity(`Enter a bid of at least INR ${money(currentMinimum)}/kg.`);
                    input.reportValidity();
                } else {
                    input.setCustomValidity("");
                }
            });
        }
    }

    function render(payload) {
        if (config.dataset.state && config.dataset.state !== payload.state) {
            window.location.reload();
            return;
        }
        config.dataset.state = payload.state;

        const currentBidVersions = {};
        payload.bids.forEach((bid) => {
            const version = String(bid.amount);
            currentBidVersions[bid.id] = version;
            if (config.dataset.voiceInitialized === "true" && config._voiceBidVersions[bid.id] !== version) {
                window.dispatchEvent(new CustomEvent("sempulam:auction-bid", {
                    detail: {text: `New buyer bid from ${bid.buyer}. ${bid.amount} rupees per kilogram. This is the highest bid.`}
                }));
            }
        });
        config._voiceBidVersions = currentBidVersions;
        config.dataset.voiceInitialized = "true";

        const state = document.querySelector("[data-auction-state]");
        if (state) state.textContent = payload.state === "open" ? "BIDDING LIVE"
            : payload.state === "scheduled" ? "SCHEDULED"
                : payload.state === "awarded" ? "AWARDED" : payload.state.toUpperCase();
        const deadline = document.querySelector("[data-auction-deadline]");
        if (deadline) deadline.textContent = payload.closes;
        const current = document.querySelector("[data-current-bid]");
        if (current) current.textContent = payload.top_bid
            ? "INR " + money(payload.top_bid) + "/kg"
            : "No bids yet";
        const bidderCount = document.querySelector("[data-bidder-count]");
        if (bidderCount) bidderCount.textContent = String(payload.bidder_count);
        const bidCount = document.querySelector("[data-bid-count]");
        if (bidCount) bidCount.textContent = String(payload.bid_count);
        if (payload.state === "open") quickButtons(payload.minimum_next_bid, config.dataset.increment);

        const list = document.querySelector("[data-seller-auction-bids]");
        if (!list) return;
        list.replaceChildren();
        if (!payload.bids.length) {
            const empty = document.createElement("p");
            empty.className = "empty-state";
            empty.textContent = "No buyer bids yet. Buyers can start at the listed price.";
            list.append(empty);
            return;
        }
        payload.bids.forEach((bid, index) => {
            const row = document.createElement("article");
            row.className = "seller-auction-bid" + (index === 0 ? " is-leading" : "");
            const buyer = document.createElement("div");
            const name = document.createElement("strong");
            name.textContent = bid.buyer;
            const time = document.createElement("small");
            time.textContent = bid.created_at;
            buyer.append(name, time);
            const amount = document.createElement("strong");
            amount.textContent = "INR " + money(bid.amount) + "/kg";
            row.append(buyer, amount);
            list.append(row);
        });
    }

    async function update() {
        if (document.hidden) return;
        try {
            const response = await fetch(config.dataset.liveUrl, {
                headers: {"X-Requested-With": "XMLHttpRequest"},
                cache: "no-store"
            });
            if (response.ok) render(await response.json());
        } catch (_error) {
            // Keep the last visible prices if the connection briefly drops.
        }
    }

    quickButtons(config.dataset.minimumNext, config.dataset.increment);
    update();
    window.setInterval(update, 4000);
})();
