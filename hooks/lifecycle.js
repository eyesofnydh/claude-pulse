#!/usr/bin/env node
"use strict";
// Existing Claude installations call this entry point for start and end.
require("./update").run(process.argv[2],process.argv[3]);
