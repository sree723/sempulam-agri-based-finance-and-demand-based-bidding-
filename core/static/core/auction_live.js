(() => {
    const boards = [...document.querySelectorAll(".auction-board[data-auction-id]")];
    if (!boards.length) return;

    if (!document.body.classList.contains("auction-room-page")) {
        boards.forEach((board) => {
            const heading = board.querySelector(".auction-board-head");
            if (!heading || heading.querySelector(".auction-room-link")) return;
            const link = document.createElement("a");
            link.className = "auction-room-link";
            link.href = `/buyer/marketplace/${board.dataset.auctionId}/auction/`;
            link.textContent = "Open auction room →";
            heading.append(link);
        });
    }

    const textNode = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        node.textContent = text;
        return node;
    };

    function renderBoard(board, auction) {
        if (board.dataset.auctionState && board.dataset.auctionState !== auction.state) {
            window.location.reload();
            return;
        }
        board.dataset.auctionState = auction.state;
        const currentBidVersions = {};
        auction.bids.forEach((bid) => {
            const version = `${bid.price}:${bid.quantity}:${bid.history.length}`;
            currentBidVersions[bid.id] = version;
            if (board.dataset.voiceInitialized === "true" && board._voiceBidVersions[bid.id] !== version) {
                const leading = bid.id === auction.leading_bid_id ? " This is currently the lowest offer." : "";
                window.dispatchEvent(new CustomEvent("sempulam:auction-bid", {
                    detail: {text: `New supplier offer from ${bid.seller}. ${bid.price} rupees per kilogram for ${Number(bid.quantity).toLocaleString("en-IN")} kilograms.${leading}`}
                }));
            }
        });
        if (board.dataset.voiceInitialized === "true") {
            board._voiceBidVersions = currentBidVersions;
        } else {
            board._voiceBidVersions = currentBidVersions;
            board.dataset.voiceInitialized = "true";
        }
        const signature = JSON.stringify({state: auction.state, bids: auction.bids});
        if (board.dataset.signature === signature) return;
        board.dataset.signature = signature;

        const badge = board.querySelector(".auction-state-badge");
        if (badge) {
            badge.className = "auction-state-badge";
            if (auction.state === "scheduled") {
                badge.classList.add("auction-scheduled");
                badge.textContent = `AUCTION STARTS ${auction.starts}`;
            } else if (auction.state === "open") {
                badge.classList.add("auction-live");
                badge.textContent = `BIDDING OPEN - closes ${auction.closes}`;
            } else {
                badge.classList.add("auction-closed");
                badge.textContent = "BIDDING CLOSED";
            }
        }

        const list = board.querySelector(".auction-offer-list");
        if (!list) return;
        const participantCount = board.querySelector("[data-auction-participants]");
        if (participantCount) participantCount.textContent = String(auction.bids.length);
        const participantLabel = board.querySelector("[data-auction-participant-label]");
        if (participantLabel) participantLabel.textContent = auction.bids.length === 1
            ? "supplier has placed a bid"
            : "suppliers have placed bids";
        renderQuickPrices(board, auction);
        const fragment = document.createDocumentFragment();
        if (!auction.bids.length) {
            fragment.append(textNode("p", "empty-message", "No offers yet. Be the first supplier to bid at or below the buyer's target price."));
        } else {
            auction.bids.forEach((bid) => {
                const isLeading = bid.id === auction.leading_bid_id && bid.status === "pending";
                const offer = document.createElement("article");
                offer.className = `auction-offer${isLeading ? " is-leading" : ""}`;
                offer.append(textNode("div", "auction-rank", bid.status === "accepted" ? "CHOSEN" : isLeading ? "LEADING" : "OFFER"));

                const seller = document.createElement("div");
                seller.className = "auction-seller";
                seller.append(textNode("strong", "", bid.seller));
                seller.append(textNode("small", "", bid.location ? `${bid.seller_type} · ${bid.location}` : bid.seller_type));
                offer.append(seller);

                const price = document.createElement("div");
                price.className = "auction-price";
                price.append(textNode("strong", "", `INR ${bid.price}/kg`));
                price.append(textNode("small", "", `${Number(bid.quantity).toLocaleString("en-IN")} kg · ${bid.created_at}`));
                offer.append(price);
                fragment.append(offer);

                bid.history.forEach((revision) => {
                    fragment.append(textNode("div", "auction-history", `Offer updated to INR ${revision.price}/kg · ${Number(revision.quantity).toLocaleString("en-IN")} kg · ${revision.created_at}`));
                });
            });
        }
        list.replaceChildren(fragment);

    }

    function renderQuickPrices(board, auction) {
        const forms = document.querySelectorAll(".auction-room-bid-form [data-quick-prices]");
        if (!forms.length) return;
        const target = Number(board.dataset.buyerTarget);
        const ownId = Number(board.dataset.ownBidId || 0);
        const ownPrice = Number(board.dataset.ownPrice || 0);
        const competingLead = auction.bids.find((bid) => bid.status === "pending" && bid.id !== ownId);
        let ceiling = target;
        if (competingLead) ceiling = Math.min(ceiling, Number(competingLead.price));
        if (ownPrice > 0) ceiling = Math.min(ceiling, ownPrice);
        if (!Number.isFinite(ceiling) || ceiling <= 0) return;
        const steps = ceiling >= 1000 ? [200, 500, 800] : [ceiling * 0.03, ceiling * 0.07, ceiling * 0.13];
        const values = [...new Set(steps.map((step) => Math.floor((ceiling - step) * 100) / 100))]
            .filter((value) => value > 0 && value < ceiling);

        forms.forEach((input) => {
            const container = input.closest("form").querySelector(".auction-quick-prices");
            if (!container) return;
            const signature = values.join(",");
            if (container.dataset.signature === signature) return;
            container.dataset.signature = signature;
            container.replaceChildren();
            values.forEach((value) => {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "auction-quick-price";
                button.textContent = `INR ${value.toLocaleString("en-IN")}/kg`;
                button.addEventListener("click", () => {
                    input.value = value.toFixed(2);
                    input.dispatchEvent(new Event("input", {bubbles: true}));
                    input.dispatchEvent(new Event("change", {bubbles: true}));
                });
                container.append(button);
            });
        });
    }

    let polling = false;
    async function pollAuctions() {
        if (polling || document.hidden) return;
        polling = true;
        const ids = boards.map((board) => board.dataset.auctionId).join(",");
        const url = `${boards[0].dataset.liveUrl}?ids=${encodeURIComponent(ids)}`;
        try {
            const response = await fetch(url, {headers: {"X-Requested-With": "XMLHttpRequest"}, cache: "no-store"});
            if (!response.ok) return;
            const payload = await response.json();
            payload.auctions.forEach((auction) => {
                const board = boards.find((item) => item.dataset.auctionId === String(auction.id));
                if (board) renderBoard(board, auction);
            });
        } catch (_error) {
            // Keep showing the last known bids if the connection is interrupted.
        } finally {
            polling = false;
        }
    }

    pollAuctions();
    window.setInterval(pollAuctions, 4000);
})();
