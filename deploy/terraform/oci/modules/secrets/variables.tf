variable "name_prefix" { type = string }
variable "compartment_ocid" { type = string }
variable "secrets" {
  description = "Map of secret name => value. Empty values are skipped."
  type        = map(string)
  sensitive   = true
  default     = {}
}
variable "tags" { type = map(string) }
