# Data visibility: who sees which project data

**Admin → Users → Data visibility** lets an admin hide project data from some people.

Every rule works **on the server**: hidden data is taken out before a page is built. It never reaches the person's browser. That includes the page, the search lists, the charts, the totals and anything they could download.

## 1. A rule, step by step

| Step | Choice | What it means |
|---|---|---|
| 1. Project | QES, FDI, … | The list comes from the projects the app has. A new project, such as the Labour Force Survey, appears once it is added. |
| 2. What to hide | **Entire project** | The project's Home card, its card on its department's page (Economic / Social Surveys) and its pages; the department's tab too, when no other survey is left in it |
| | **Pages and reports** | Home card (the Frame ID list), Calculations page, Comparison page, Trend charts, Survey-form details, ISIC classification check |
| | **Fields** | One or more figures or details of the project, for example Revenue, Value added, Current assets, the establishment name, the licence number, or the auditor and enumerator names |
| | **Specific records** | The records whose Frame ID, licence number, region, stratum, ISIC4 code or quarter (survey wave) is one of the values entered |
| 3. How | **Remove completely** | It does not appear at all: no row, no column, no chart line, no search entry |
| | **Mask** | It appears, but every value shows as **●●●●** (Restricted) |
| 4. Hide from | **Roles** | Supervisors, Controllers or Users |
| | **Specific users** | Any accounts; search by name or username |
| | **Everyone** | Everyone who signs in. Admins only when **Include admins** is ticked |
| 5. Status | On / off; From / Until dates | A rule counts only while it is on and, if dates are set, between them. Both days count, in UAE time. |
| 6. Reason / notes | Free text | Why the data is hidden. It is kept with the rule and in the audit log. |

**Figures worked out from a hidden figure are hidden too, the same way.** The form lists them as you tick, under "Also hidden".
- **QES:** hiding Revenue also hides Total production, Value added and Profit. Hiding Compensation also hides Average compensation.
- **FDI:** hiding Current assets also hides Total assets and Calculated equity.

## 2. When rules overlap

1. **A rule that names the user wins over a role rule or an "everyone" rule.** For example, a role rule removes Revenue from Users, but a rule for Fatima only masks it. Fatima then sees it masked.
2. **Between rules at the same level, the stricter one wins:** Remove beats Mask.

Someone affected by a rule sees a small note: "Some data is restricted for your role." The note never says what was hidden.

## 3. Admins

- **Admins are the super admins.** A rule never applies to them unless:
  - it is for **Everyone** with **Include admins** ticked, or
  - it names them as users.
- **Admins always keep the Admin page,** so they can change or delete any rule.
- **The import history follows the rules too:** when a rule includes admins, Admin → Database import history (the page and its Excel download) leaves out or masks the same data.

## 4. Preview

There are two ways to preview:
- **Preview this rule:** in the rule form, pick a role or a user and select **Preview this rule**. The pages open as that person would see them, with the rule exactly as it is in the form, **before it is saved**.
- **Preview as:** above the rules list, pick a project and a role or user. This shows how the saved rules look to that person.

While a preview is on, a yellow bar at the top names who you are seeing the pages as. **End preview** returns to the Admin page.
- **A user preview** also shows that user's own Frame IDs.
- **A role preview** applies the role's rules, but the Frame IDs shown are still your own.

## 5. The rules list and the audit log

- **The table:** every rule, with its project, what is hidden, from whom, the method, its status and when it was created.
- **Filters:** by project, by role, or **Rules for a user**. That last filter shows every rule that applies to the user, whether through their name, their role or "everyone".
- **Actions:**
  - **Edit**
  - **Duplicate:** the copy starts off; change it, then turn it on.
  - **Turn on / off**
  - **Delete:** asks first, and cannot be undone.
- **Audit log** (admins only): every create, edit, turn on, turn off, duplicate and delete, with the admin, the UAE time, and the rule before and after. Each change is also in Action logs → User logs as `VISIBILITY_RULE_*`. Previews are logged as `VISIBILITY_PREVIEW_STARTED` and `VISIBILITY_PREVIEW_ENDED`.

## 6. Where it is in the code

| Part | File |
|---|---|
| Rules, precedence, worked-out figures, masking | `app/visibility.py` |
| The value that stands in for hidden data (●●●●) | `app/restricted.py` |
| Tables `visibility_rules`, `visibility_rules_audit` (in `main.db`) | `app/database.py` |
| Applied to Home, the Calculations and Comparison pages, search lists and the import history; the Admin card's routes | `app/app.py` |
| Admin card | `app/templates/admin.html` (`#visibility`) |
| Tests (dummy data only) | `tests/test_visibility.py` |
