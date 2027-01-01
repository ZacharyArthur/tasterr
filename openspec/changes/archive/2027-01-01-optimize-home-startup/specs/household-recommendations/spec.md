## ADDED Requirements

### Requirement: Overlapping sources preserve the household candidate union

A validated blend SHALL apply the same bounded recommendation source reads
within each member as personal recommendations. It SHALL preserve ascending
member ID order, every member's veto and the shared 150-title limit. With the
same inputs and timely data, the combined profile, scores, diversity and ordered
summaries SHALL match sequential processing.

#### Scenario: A later member vetoes an early candidate
- **WHEN** a title appears in the first member's fastest source but another selected member hid or engaged with it
- **THEN** the title consumes no union slot and cannot appear in the blend

#### Scenario: Members contribute overlapping pools
- **WHEN** a valid audience arrives in reverse ID order and overlapping sources return more unique eligible titles than fit
- **THEN** the first summary in canonical member and source order wins, duplicates consume no space and work stops at the shared cap
- **AND** only the final permitted rail or the existing empty outcome reaches the caller

#### Scenario: The audience cannot be served
- **WHEN** the household gate rejects the request or an audience member lacks a usable profile
- **THEN** existing admission and failure rules apply without computing a partial blend or disclosing member details
