(() => {
    const preview = document.querySelector("[data-harvest-price-preview]");
    if (!preview) return;

    const crop = document.getElementById("id_crop_name");
    const duration = document.getElementById("id_cultivation_duration_months");
    const harvestDate = document.getElementById("id_expected_harvest_date");
    const sellingPrice = document.getElementById("id_expected_selling_price");
    if (!crop || !duration || !harvestDate || !sellingPrice) return;

    const sellingPriceRow = sellingPrice.closest("p");
    if (sellingPriceRow) sellingPriceRow.insertAdjacentElement("afterend", preview);
    preview.hidden = false;

    let requestNumber = 0;
    let debounceTimer;

    function dateAfterMonths(months) {
        const today = new Date();
        const targetMonth = new Date(today.getFullYear(), today.getMonth() + months, 1);
        const lastDay = new Date(targetMonth.getFullYear(), targetMonth.getMonth() + 1, 0).getDate();
        const day = Math.min(today.getDate(), lastDay);
        return `${targetMonth.getFullYear()}-${String(targetMonth.getMonth() + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
    }

    function updateHarvestDate() {
        const months = Number.parseInt(duration.value, 10);
        if (Number.isInteger(months) && months > 0 && months <= 120) {
            harvestDate.value = dateAfterMonths(months);
        }
    }

    async function loadForecast() {
        const currentRequest = ++requestNumber;
        const cropName = crop.value.trim();
        if (!cropName || !harvestDate.value) {
            preview.textContent = "Enter a crop name and cultivation period to see its expected harvest month and price range.";
            return;
        }

        const target = new Date(`${harvestDate.value}T12:00:00`);
        const monthName = new Intl.DateTimeFormat("en-IN", {month: "long", year: "numeric"}).format(target);
        preview.textContent = `Checking the ${monthName} price estimate…`;
        const params = new URLSearchParams({
            crop: cropName,
            state: preview.dataset.state || "",
            harvest_date: harvestDate.value,
        });
        try {
            const response = await fetch(`${preview.dataset.url}?${params}`, {cache: "no-store"});
            const result = await response.json();
            if (currentRequest !== requestNumber) return;
            if (!response.ok || !result.available) {
                preview.textContent = `${monthName}: ${result.message || "No forecast available for this crop."}`;
                return;
            }
            preview.replaceChildren();
            const heading = document.createElement("strong");
            heading.textContent = `Estimated price for ${monthName}`;
            const range = document.createElement("p");
            range.textContent = `INR ${Number(result.min_price).toLocaleString("en-IN")}–${Number(result.max_price).toLocaleString("en-IN")} per quintal`;
            const note = document.createElement("small");
            const historyEndText = result.model_date_range?.[1] || "unknown";
            const beyondTraining = result.model_date_range?.[1]
                && target > new Date(`${result.model_date_range[1]}T12:00:00`);
            const extrapolationNote = beyondTraining
                ? ` The harvest month is after the training data ended (${historyEndText}), so this is a rough extrapolation and may be unreliable.`
                : "";
            note.textContent = `Model estimate based on the selected crop, land state, and harvest month. It is not a guaranteed market price. Validation error: about INR ${Number(result.mae_min).toLocaleString("en-IN")}–${Number(result.mae_max).toLocaleString("en-IN")} per quintal. Training data through ${historyEndText}.${extrapolationNote}`;
            preview.append(heading, range, note);
            const midpoint = (Number(result.min_price) + Number(result.max_price)) / 2;
            const useEstimate = document.createElement("button");
            useEstimate.type = "button";
            useEstimate.className = "harvest-price-use";
            useEstimate.textContent = "Use range midpoint as my planning price";
            useEstimate.addEventListener("click", () => {
                sellingPrice.value = midpoint.toFixed(2);
                sellingPrice.dispatchEvent(new Event("input", {bubbles: true}));
                sellingPrice.dispatchEvent(new Event("change", {bubbles: true}));
            });
            preview.appendChild(useEstimate);
        } catch (_error) {
            if (currentRequest === requestNumber) preview.textContent = "Price estimate is temporarily unavailable. Your crop details can still be saved.";
        }
    }

    function scheduleForecast() {
        window.clearTimeout(debounceTimer);
        debounceTimer = window.setTimeout(loadForecast, 300);
    }

    duration.addEventListener("input", () => {
        updateHarvestDate();
        scheduleForecast();
    });
    duration.addEventListener("change", updateHarvestDate);
    crop.addEventListener("input", scheduleForecast);
    crop.addEventListener("change", scheduleForecast);
    harvestDate.addEventListener("change", scheduleForecast);

    if (!harvestDate.value) updateHarvestDate();
    loadForecast();
})();
