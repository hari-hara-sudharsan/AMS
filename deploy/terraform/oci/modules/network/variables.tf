variable "name_prefix" { type = string }
variable "compartment_ocid" { type = string }
variable "vcn_cidr" { type = string }
variable "subnet_cidrs" { type = map(string) }
variable "tags" { type = map(string) }
