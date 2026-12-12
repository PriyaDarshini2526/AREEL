
const pdfInput = document.getElementById("pdf");
const fileName = document.getElementById("file-name");

if (pdfInput && fileName) {
    pdfInput.addEventListener("change", () => {
        const file = pdfInput.files[0];

        if (!file) {
            fileName.textContent = "No file selected";
            return;
        }

        if (!file.name.toLowerCase().endsWith(".pdf")) {
            fileName.textContent = "Please select a PDF file.";
            pdfInput.value = "";
            return;
        }

        const maxSize = 15 * 1024 * 1024;

        if (file.size > maxSize) {
            fileName.textContent = "File is too large. Maximum size is 15 MB.";
            pdfInput.value = "";
            return;
        }

        fileName.textContent = "📄 " + file.name;
    });
}

const uploadForm = document.querySelector("form");

if (uploadForm) {
    uploadForm.addEventListener("submit", () => {
        const button = uploadForm.querySelector("button[type='submit']");

        if (button && pdfInput && pdfInput.files.length > 0) {
            button.disabled = true;
            button.innerHTML = "Transforming your PDF...";
        }
    });
}
