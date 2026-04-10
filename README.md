# Calco ERP

Custom Frappe/ERPNext app for Calco PolyTechnik Pvt Ltd.

## Install

```bash
bench get-app <repo-url>
bench --site <site-name> install-app calco_erp
bench --site <site-name> migrate
```

## Notes

- Python dependencies are listed in `requirements.txt`.
- Frappe modules are registered in `calco_erp/modules.txt`.
- Patches are registered in `calco_erp/patches.txt`.
