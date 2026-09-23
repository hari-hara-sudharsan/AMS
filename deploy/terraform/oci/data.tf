# External resources that already exist and are NOT managed by this stack.
# We only READ them (AD context) to wire the app together.
#
# NOTE: the Ubuntu platform-image lookup (`oci_core_images`) that used to
# live here was removed along with modules/vm_backend — there is no VM in
# this design anymore, so no Compute image needs resolving. See ./README.md.

data "oci_identity_availability_domains" "ads" {
  compartment_id = var.tenancy_ocid
}
