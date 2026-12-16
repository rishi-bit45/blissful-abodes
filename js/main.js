document.addEventListener("DOMContentLoaded", () => {
    const today = new Date().toISOString().split("T")[0];

    document.querySelectorAll(".booking-form").forEach((form) => {
        const checkIn = form.querySelector('input[name="check_in"]');
        const checkOut = form.querySelector('input[name="check_out"]');

        if (checkIn && checkOut) {
            checkIn.min = today;
            checkOut.min = today;

            checkIn.addEventListener("change", () => {
                checkOut.min = checkIn.value || today;
                if (checkOut.value && checkOut.value <= checkIn.value) {
                    checkOut.value = "";
                }
            });
        }
    });
});