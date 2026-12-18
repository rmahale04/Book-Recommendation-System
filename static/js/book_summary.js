document.addEventListener("DOMContentLoaded", () => {
    const dialog = document.getElementById("rnSummaryDialog");
    const openers = document.querySelectorAll("[data-summary-open]");
    if (!dialog || !openers.length) return;
    const quick = dialog.querySelector("[data-summary-quick]");
    const detailed = dialog.querySelector("[data-summary-detailed]");
    const quickPanel = dialog.querySelector("[data-summary-quick-panel]");
    const warning = dialog.querySelector("[data-summary-warning]");
    const detailedPanel = dialog.querySelector("[data-summary-detailed-panel]");
    const confirm = dialog.querySelector("[data-summary-confirm]");
    const scrollArea = dialog.querySelector(".rn-summary-content");
    let opener = null;

    function show(mode) {
        quickPanel.hidden = mode !== "quick";
        warning.hidden = mode !== "warning";
        detailedPanel.hidden = mode !== "detailed";
        quick.setAttribute("aria-pressed", String(mode === "quick"));
        detailed.setAttribute("aria-pressed", String(mode !== "quick"));
        scrollArea.scrollTop = 0;
    }

    openers.forEach(button => button.addEventListener("click", () => {
        if (dialog.open) return;
        opener = button;
        show("quick");
        dialog.showModal();
        // The PDF reader listens for this event to pause ongoing narration.
        document.dispatchEvent(new Event("readnext:summary-open"));
    }));

    quick.addEventListener("click", () => show("quick"));
    // detailed.addEventListener("click", () => {
    //     show("warning");
    //     dialog.querySelector("[data-summary-back]").focus();
    // });
    
    detailed.addEventListener("click", () => {
        if (dialog.dataset.academic === "true") {
            show("detailed");
            return;
        }
        show("warning");
        dialog.querySelector("[data-summary-back]").focus();
    });
    
    dialog.querySelector("[data-summary-back]").addEventListener("click", () => {
        show("quick");
        quick.focus();
    });
    confirm.addEventListener("click", () => {
        show("detailed");
        detailed.focus();
    });
    dialog.querySelectorAll("[data-summary-close]").forEach(button =>
        button.addEventListener("click", () => dialog.close()));
    dialog.addEventListener("close", () => {
        show("quick");
        if (opener) opener.focus();
    });
});
