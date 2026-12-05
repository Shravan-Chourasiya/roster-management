# Approach Note — Smart Roster Management System

## 1. Overview

The Smart Roster Management System is designed to simplify monthly workforce scheduling for a customer-experience operations company that manages multiple brands, processes and employee teams.

The primary objective is to generate reliable monthly rosters while considering employee assignments, availability, weekly offs, client-specific operating calendars and minimum staffing requirements.

The system also helps operations managers identify staffing shortages, scheduling conflicts and other constraint violations, while retaining the ability to review and modify generated rosters.

The solution focuses on maintaining a balance between automated scheduling and human oversight.

## 2. Technology Stack and Architecture

The application follows a frontend-backend architecture.

- **Frontend:** React with TypeScript, providing interfaces for employees, clients and company management.
- **Backend:** Python with Django and Django REST Framework, handling business logic, APIs, authentication integration and data management.
- **Database:** PostgreSQL hosted through Supabase.
- **Scheduling Engine:** A standalone Python module responsible for roster generation, candidate selection and conflict detection.

The scheduling engine is deliberately separated from Django's database operations. This allows the scheduling logic to work with structured input data without being tightly coupled to the application's database or API layer.

The data-fetching module retrieves the necessary information through Django ORM and prepares it for the scheduling engine. The generated results are then returned to the backend for validation, persistence and presentation through the frontend.

## 3. Database Design

The database is organised around eight primary domain models:

1. **Company:** Stores company-level information and configuration.
2. **Employee:** Stores employee details, availability, weekly-off preferences and assignment information.
3. **Client:** Represents the brands served by the company, including their processes, staffing requirements, operating days and public holidays.
4. **EmployeeHistory:** Maintains relevant employee-related historical information.
5. **ClientHistory:** Maintains relevant client-related historical information.
6. **Pod:** Represents employee groups and their designated pod leads.
7. **OperatingRule:** Stores additional scheduling rules applicable to the company, clients or individual processes.
8. **Roster:** Stores monthly roster information, including generated assignments, validation results and associated conflicts.

Structured JSON fields are used where the underlying information can vary between clients or processes. For example, different processes belonging to the same client may have different staffing requirements and operating calendars.

This approach avoids introducing unnecessary tables for every variation in business rules while keeping the main domain entities distinct.

## 4. Roster Generation Approach

The scheduling engine uses a deterministic, rule-based greedy allocation approach.

The generation process follows these general steps:

1. Identify the clients and processes that operate during the selected month.
2. Determine the daily staffing requirements for each operating process.
3. Identify employees eligible for the corresponding client and process.
4. Check employee availability, weekly offs, leave and other mandatory restrictions.
5. Exclude employees who already have incompatible assignments on the same date.
6. Rank eligible candidates using basic workload-balancing considerations.
7. Allocate employees until the staffing requirement is satisfied or no eligible candidates remain.
8. Validate the resulting roster against the applicable scheduling constraints.
9. Generate structured conflicts for unfilled positions and other detected issues.

The algorithm prioritises valid assignments over filling every staffing position. If sufficient eligible employees are unavailable, the system reports the remaining coverage gap rather than creating an invalid assignment.

The allocation process is deterministic, making its results easier to reproduce, test and explain.

## 5. Handling Different Staffing Models

The system is designed to accommodate different client staffing arrangements.

For brands with a single dedicated employee, that employee can be assigned responsibility for the brand's applicable processes.

For brands with multiple employees, responsibilities can be distributed across processes or shared where additional coverage is required.

Employee-to-client and employee-to-process eligibility is important because an employee should not automatically be considered available for every client simply because their process designation matches.

The scheduling engine uses assignment information to determine which employees can be considered for each staffing requirement.

This allows the system to represent both dedicated and shared workforce arrangements.

## 6. Hard Constraints and Soft Constraints

Scheduling rules are divided into two categories.

**Hard constraints** are mandatory conditions that must not be violated. These include:

- Employee active status and assignment eligibility.
- Approved leave and mandatory unavailability.
- Weekly offs where configured as mandatory.
- Client and process operating calendars.
- Public holiday restrictions.
- Minimum staffing requirements.
- Incompatible overlapping assignments.
- Applicable company and process-level scheduling limits.

**Soft constraints** represent preferences that the scheduling engine should try to satisfy where possible. These include:

- Preferred weekly-off days.
- Workload distribution.
- Avoiding excessive consecutive working days where configured as a preference.
- Assignment continuity.
- Fair distribution of weekend and holiday work.

Hard constraints always take priority. Soft preferences are considered only when they do not compromise mandatory scheduling requirements.

## 7. Conflict Detection and Reporting

Conflict detection is an important part of the scheduling process.

Instead of silently generating incomplete or invalid schedules, the engine produces structured conflict information containing relevant details such as:

- Conflict category and severity.
- Affected date.
- Client and process.
- Required and allocated employee counts.
- Number of unfilled positions.
- A description of the issue.
- A suggested corrective action.

Examples include insufficient staffing, employee unavailability, assignment conflicts and operating-calendar issues.

Conflict information is intended to be presented according to the responsibilities of different users:

- **Company management:** Visibility into company-wide scheduling issues.
- **Pod leads:** Visibility into relevant issues involving their pod members.
- **Clients:** Visibility into operational coverage issues concerning their own processes.

The backend is responsible for enforcing access restrictions and ensuring that users only receive information they are authorised to view.

## 8. Automation and Human Oversight

The system automates the repetitive parts of roster preparation, including employee selection, daily allocation, workload-based candidate ranking and conflict identification.

However, operational decisions remain under human control.

Managers can review generated rosters, investigate conflicts, make manual changes and decide how to resolve staffing shortages.

This approach is intentional: scheduling can be automated to reduce manual effort, but operational managers should retain control over decisions that may require business context or exceptions.

## 9. Scalability and Future Improvements

If the company doubled its workforce and client count, I would focus on improving the efficiency of data retrieval and scheduling.

Potential improvements include:

- More efficient database queries and indexing.
- Processing independent client/process schedules more efficiently.
- Improving assignment and availability management.
- Introducing more advanced workload-balancing and optimisation strategies.
- Improving roster versioning and change tracking.
- Adding more comprehensive automated tests and performance monitoring.

With one additional week, my first priority would be strengthening the scheduling workflow around changes after roster generation. This would include more comprehensive leave and comp-off handling, revalidation of manually edited rosters and a clearer replacement-allocation workflow when an employee becomes unavailable.

I would prioritise these improvements before introducing more advanced optimisation techniques.

## 10. Conclusion

The solution aims to provide a practical foundation for workforce roster management by combining structured data modelling, deterministic scheduling, constraint validation and conflict reporting.

The main design decision was to keep the scheduling engine independent of the web application while allowing the backend to manage data access, validation, permissions and persistence.

This separation makes the system easier to understand, test and extend, while keeping the scheduling process explainable and allowing operations managers to retain control over the final roster.
