(() => {
    const checkbox = document.getElementById("id_urgent_funding");
    const deadline = document.getElementById("id_funding_needed_by");
    const reason = document.getElementById("id_urgent_funding_reason");
    if (!checkbox || !deadline || !reason) return;

    const conditionalFields = [deadline, reason];
    function updateUrgentFields() {
        conditionalFields.forEach((field) => {
            const row = field.closest("p");
            if (row) row.hidden = !checkbox.checked;
            field.required = checkbox.checked;
        });
        const shareHelp = document.getElementById("id_investor_profit_share")?.closest("p")?.querySelector(".helptext");
        if (shareHelp) {
            shareHelp.textContent = checkbox.checked
                ? "For this urgent offer, set the investor's proposed profit share higher than the farmer's. This is a proposal, not a guaranteed return."
                : "Farmer and investor shares must total 100%. Any final terms need both parties' agreement.";
        }
    }

    checkbox.addEventListener("change", updateUrgentFields);
    updateUrgentFields();
})();
