provider "oci" {
  region = var.region
  # Auth via the standard OCI CLI config (~/.oci/config) or instance/workload
  # principals when run from OCI CI — no credentials are hardcoded here.
}
