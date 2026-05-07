import pandas as pd
import sys

def process_csv(input_file, output_file):
    df = pd.read_csv(input_file, dtype=str).fillna("")

    # -------------------------------
    # Drop unwanted columns
    # -------------------------------
    df = df.drop(columns=[
        "districtValue", "districtValueL1", "districtNo","id","formReferenceNo","underJo","applicantFirstNameL2",
        "applicantLastNameL2","relationNameL2","relationName","relationNameL1", "relationNameL2","formType","genderL1",	
        "isDeleted"	,"processType","buildingAddress","buildingAddressL1","joSupplementDate","joSupplementStatus",
        "partId","prlmntNameL1","districtId","isActive","relationLName","relationLNameL1","relationTypeL1",
        "revisionId","statusType","pollingDate","sectionNo","electionDate",	"electionTime","birthYear",
        "disabilityAny","disabilityType","isForm8Migration","isLocomotorDisabled","isSpeechHearingDisabled",
        "isVisuallyImpaired","otherDisability","isValidated","isWheelchairRequired","pwdMarkingFormType",	
        "pwdMarkingRefNo","pwd"	,"isVip","fullName","fullNameL1","psRoomDetails","psRoomDetailsL1","acId","districtCd",
        "modifiedDttm","atSupplementDate","atSupplementStatus"
    ], errors="ignore")
 
    # -------------------------------
    # Rename columns
    # -------------------------------
    df = df.rename(columns={
        "applicantFirstName": "first_name_english",
        "applicantFirstNameL1": "first_name_local",
        "applicantLastName": "last_name_english",
        "applicantLastNameL1": "last_name_local",
        "partSerialNumber": "part_serial_number",
        "epicNumber": "epic_number",
        "createdDttm": "last_attempt"
    })

    # -------------------------------
    # Merge epic_number + epicId
    # -------------------------------
    if "epic_number" in df.columns and "epicId" in df.columns:
        df["epic_number"] = df["epic_number"] + " (" + df["epicId"] + ")"
        df = df.drop(columns=["epicId"], errors="ignore")

    # -------------------------------
    # Split relativeFullName (English)
    # -------------------------------
    def split_name_reverse(full_name):
        if not full_name.strip():
            return "", ""
        parts = full_name.strip().rsplit(" ", 1)
        if len(parts) == 1:
            return parts[0], ""
        return parts[0], parts[1]

    df[["relative_first_name_english", "relative_last_name_english"]] = df.apply(
        lambda row: pd.Series(split_name_reverse(row.get("relativeFullName", ""))),
        axis=1
    )

    # Append relationType to last name
    if "relationType" in df.columns:
        df["relative_last_name_english"] = df["relative_last_name_english"] + " (" + df["relationType"] + ")"

    # -------------------------------
    # Split relativeFullNameL1 (Local)
    # -------------------------------
    df[["relative_first_name_local", "relative_last_name_local"]] = df.apply(
        lambda row: pd.Series(split_name_reverse(row.get("relativeFullNameL1", ""))),
        axis=1
    )

    # -------------------------------
    # Drop original relative columns
    # -------------------------------
    df = df.drop(columns=[
        "relativeFullName", "relativeFullNameL1", "relationType"
    ], errors="ignore")

    # -------------------------------
    # Create state column
    # -------------------------------
    df["state"] = (
        df.get("stateCd", "") + "-" +
        df.get("stateId", "") + "-" +
        df.get("stateName", "") + "/" +
        df.get("stateNameL1", "")
    )

    df = df.drop(columns=[
        "stateCd", "stateId", "stateName","stateNameL1"
    ], errors="ignore")

    # -------------------------------
    # Parliamentary constituency
    # -------------------------------
    df["parliamentary_constituency"] = (
        df.get("prlmntNo", "") + "-" +
        df.get("prlmntName", "")
    )
    df = df.drop(columns=["prlmntNo", "prlmntName"], errors="ignore")

    # -------------------------------
    # Assembly constituency
    # -------------------------------
    df["assembly_constituency"] = (
        df.get("acNumber", "") + "-" +
        df.get("asmblyName", "") + "/" +
        df.get("asmblyNameL1", "")
    )
    df = df.drop(columns=[
        "acNumber", "asmblyName", "asmblyNameL1"
    ], errors="ignore")

    # -------------------------------
    # Polling station
    # -------------------------------
    df["polling_station"] = (
        df.get("psbuildingName", "") + " / " +
        df.get("psBuildingNameL1", "") + " / " +
        df.get("partLatLong", "")
    )
    df = df.drop(columns=[
        "psbuildingName", "psBuildingNameL1", "partLatLong"
    ], errors="ignore")

    # -------------------------------
    # Part number name
    # -------------------------------
    df["part_number_name"] = (
        df.get("partNumber", "") + " - " +
        df.get("partName", "") + " / " +
        df.get("partNameL1", "")
    )
    df = df.drop(columns=[
        "partNumber", "partName", "partNameL1"
    ], errors="ignore")

    # -------------------------------
    # Add default columns
    # -------------------------------
    df["fetch_status"] = "completed"
    df["fetch_attempts"] = "1"

    # -------------------------------
    # Drop unwanted column
    # -------------------------------
    df = df.drop(columns=["epicDatetime"], errors="ignore")

    # -------------------------------
    # Save output
    # -------------------------------
    df.to_csv(output_file, index=False)
    print(f"✅ Processed file saved to: {output_file}")


# -------------------------------
# CLI usage
# -------------------------------
if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python script.py input.csv output.csv")
        sys.exit(1)

    input_csv = sys.argv[1]
    output_csv = sys.argv[2]

    process_csv(input_csv, output_csv)