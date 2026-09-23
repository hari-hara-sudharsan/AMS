variable "name_prefix" { type = string }
variable "project_id" { type = string }
variable "region" { type = string }
variable "subnet_cidrs" { type = map(string) }
variable "tags" { type = map(string) }
