document.addEventListener('DOMContentLoaded', () => {
    const search = document.getElementById('receipt-supplier-search');
    const supplier = document.getElementById('id_supplier');
    if (!search || !supplier) return;
    const normalize = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    search.addEventListener('input', () => {
        const query = normalize(search.value.trim());
        const taxId = /^[\d\s-]+$/.test(query) ? query.replace(/\D/g, '') : '';
        for (const option of supplier.options) {
            const text = normalize(option.textContent);
            option.hidden = Boolean(option.value && !option.selected && !text.includes(query) &&
                !(taxId && text.replace(/\D/g, '').includes(taxId)));
        }
    });
});
