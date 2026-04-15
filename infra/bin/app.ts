#!/usr/bin/env node
import * as cdk from "aws-cdk-lib";
import { StockMasterStack } from "../lib/stock-master-stack";

const app = new cdk.App();
new StockMasterStack(app, "StockMasterStack", {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION ?? "ap-south-1",
  },
});
