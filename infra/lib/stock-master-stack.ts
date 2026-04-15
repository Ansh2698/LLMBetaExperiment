import * as path from "path";
import * as cdk from "aws-cdk-lib";
import { Construct } from "constructs";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as s3deploy from "aws-cdk-lib/aws-s3-deployment";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as apigateway from "aws-cdk-lib/aws-apigateway";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";

export class StockMasterStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    const backendRoot = path.join(__dirname, "..", "..", "backend");

    // --- DynamoDB Tables ---

    const portfolioTable = new dynamodb.Table(this, "PortfolioTable", {
      tableName: "StockMaster-Portfolio",
      partitionKey: { name: "PK", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "SK", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const analysisResultsTable = new dynamodb.Table(this, "AnalysisResultsTable", {
      tableName: "StockMaster-AnalysisResults",
      partitionKey: { name: "PK", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "SK", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const concallHistoryTable = new dynamodb.Table(this, "ConcallHistoryTable", {
      tableName: "StockMaster-ConcallHistory",
      partitionKey: { name: "PK", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "SK", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const contextTable = new dynamodb.Table(this, "ContextTable", {
      tableName: "StockMaster-Context",
      partitionKey: { name: "PK", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "SK", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // --- S3 Buckets ---

    const frontendBucket = new s3.Bucket(this, "FrontendBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });

    const dataBucket = new s3.Bucket(this, "DataBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });

    // --- Lambda Layer ---

    const commonLayer = new lambda.LayerVersion(this, "CommonLayer", {
      code: lambda.Code.fromAsset(path.join(backendRoot, "layers", "common")),
      compatibleRuntimes: [lambda.Runtime.PYTHON_3_11],
      description: "Shared DynamoDB helpers, API response formatters, NSE symbols",
    });

    // --- Lambda Functions ---

    const portfolioFn = new lambda.Function(this, "PortfolioFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "portfolio")),
      layers: [commonLayer],
      environment: { PORTFOLIO_TABLE: portfolioTable.tableName },
      timeout: cdk.Duration.seconds(10),
    });
    portfolioTable.grantReadWriteData(portfolioFn);

    const priceCollectorFn = new lambda.Function(this, "PriceCollectorFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "price_collector.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "collector")),
      layers: [commonLayer],
      environment: {
        ANALYSIS_TABLE: analysisResultsTable.tableName,
        DATA_BUCKET: dataBucket.bucketName,
      },
      timeout: cdk.Duration.minutes(15),
      memorySize: 512,
    });
    analysisResultsTable.grantReadWriteData(priceCollectorFn);
    dataBucket.grantReadWrite(priceCollectorFn);

    const announcementCollectorFn = new lambda.Function(this, "AnnouncementCollectorFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "announcement_collector.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "collector")),
      layers: [commonLayer],
      environment: {
        ANALYSIS_TABLE: analysisResultsTable.tableName,
        DATA_BUCKET: dataBucket.bucketName,
      },
      timeout: cdk.Duration.minutes(15),
      memorySize: 512,
    });
    analysisResultsTable.grantReadWriteData(announcementCollectorFn);
    dataBucket.grantReadWrite(announcementCollectorFn);

    const concallCollectorFn = new lambda.Function(this, "ConcallCollectorFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "concall_collector.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "collector")),
      layers: [commonLayer],
      environment: {
        CONCALL_TABLE: concallHistoryTable.tableName,
        ANALYSIS_TABLE: analysisResultsTable.tableName,
        DATA_BUCKET: dataBucket.bucketName,
      },
      timeout: cdk.Duration.minutes(15),
      memorySize: 256,
    });
    concallHistoryTable.grantReadWriteData(concallCollectorFn);
    analysisResultsTable.grantReadWriteData(concallCollectorFn);
    dataBucket.grantReadWrite(concallCollectorFn);

    const fundamentalsCollectorFn = new lambda.Function(this, "FundamentalsCollectorFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "fundamentals_collector.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "collector")),
      layers: [commonLayer],
      environment: {
        ANALYSIS_TABLE: analysisResultsTable.tableName,
        DATA_BUCKET: dataBucket.bucketName,
      },
      timeout: cdk.Duration.minutes(15),
      memorySize: 256,
    });
    analysisResultsTable.grantReadWriteData(fundamentalsCollectorFn);
    dataBucket.grantReadWrite(fundamentalsCollectorFn);

    const uploadFn = new lambda.Function(this, "UploadFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "upload")),
      layers: [commonLayer],
      environment: {
        CONCALL_TABLE: concallHistoryTable.tableName,
        DATA_BUCKET: dataBucket.bucketName,
      },
      timeout: cdk.Duration.seconds(30),
      memorySize: 256,
    });
    concallHistoryTable.grantReadWriteData(uploadFn);
    dataBucket.grantReadWrite(uploadFn);
    uploadFn.addToRolePolicy(
      new cdk.aws_iam.PolicyStatement({
        actions: ["textract:DetectDocumentText"],
        resources: ["*"],
      })
    );

    const analyzerFn = new lambda.Function(this, "AnalyzerFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "analyzer")),
      layers: [commonLayer],
      environment: {
        ANALYSIS_TABLE: analysisResultsTable.tableName,
        CONCALL_TABLE: concallHistoryTable.tableName,
        DATA_BUCKET: dataBucket.bucketName,
        PROMPTS_PREFIX: "prompts/",
        CONTEXT_TABLE: contextTable.tableName,
      },
      timeout: cdk.Duration.minutes(10),
      memorySize: 512,
    });
    analysisResultsTable.grantReadWriteData(analyzerFn);
    concallHistoryTable.grantReadData(analyzerFn);
    contextTable.grantReadWriteData(analyzerFn);
    dataBucket.grantRead(analyzerFn);
    analyzerFn.addToRolePolicy(
      new cdk.aws_iam.PolicyStatement({
        actions: ["bedrock:InvokeModel"],
        resources: ["*"],
      })
    );

    const analysisFn = new lambda.Function(this, "AnalysisResultsFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "analysis")),
      layers: [commonLayer],
      environment: { ANALYSIS_TABLE: analysisResultsTable.tableName },
      timeout: cdk.Duration.seconds(30),
    });
    analysisResultsTable.grantReadData(analysisFn);

    // Upload prompts to S3
    new s3deploy.BucketDeployment(this, "DeployPrompts", {
      sources: [s3deploy.Source.asset("../prompts")],
      destinationBucket: dataBucket,
      destinationKeyPrefix: "prompts",
    });

    // --- Orchestrator Lambda (just reads portfolio) ---

    const orchestratorFn = new lambda.Function(this, "OrchestratorFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "orchestrator")),
      layers: [commonLayer],
      environment: { PORTFOLIO_TABLE: portfolioTable.tableName },
      timeout: cdk.Duration.seconds(10),
    });
    portfolioTable.grantReadData(orchestratorFn);

    // --- Step Functions Pipeline ---
    // Architecture: GetPortfolio → Map (per stock) → [Parallel Collectors → Analyze]
    // Each stock runs independently in parallel for full isolation and speed.

    // Step 1: Get portfolio symbols
    const getPortfolio = new tasks.LambdaInvoke(this, "GetPortfolio", {
      lambdaFunction: orchestratorFn,
      resultSelector: {
        "symbols.$": "$.Payload.symbols",
        "stock_meta.$": "$.Payload.stock_meta",
      },
      resultPath: "$.portfolio",
    });

    // Step 2: Per-stock pipeline (collect + analyze) via Map
    // Each iteration processes ONE stock through collectors then analyzer

    const collectPrice = new tasks.LambdaInvoke(this, "CollectPrices", {
      lambdaFunction: priceCollectorFn,
      payload: sfn.TaskInput.fromObject({
        "symbols.$": "States.Array($.symbol)",
      }),
      resultPath: "$.priceResult",
      retryOnServiceExceptions: true,
    });
    collectPrice.addRetry({ maxAttempts: 2, backoffRate: 2 });

    const collectAnnouncements = new tasks.LambdaInvoke(this, "CollectAnnouncements", {
      lambdaFunction: announcementCollectorFn,
      payload: sfn.TaskInput.fromObject({
        "symbols.$": "States.Array($.symbol)",
      }),
      resultPath: "$.announcementResult",
      retryOnServiceExceptions: true,
    });
    collectAnnouncements.addRetry({ maxAttempts: 2, backoffRate: 2 });

    const collectConcalls = new tasks.LambdaInvoke(this, "CollectConcalls", {
      lambdaFunction: concallCollectorFn,
      payload: sfn.TaskInput.fromObject({
        "symbols.$": "States.Array($.symbol)",
      }),
      resultPath: "$.concallResult",
      retryOnServiceExceptions: true,
    });
    collectConcalls.addRetry({ maxAttempts: 2, backoffRate: 2 });

    const collectFundamentals = new tasks.LambdaInvoke(this, "CollectFundamentals", {
      lambdaFunction: fundamentalsCollectorFn,
      payload: sfn.TaskInput.fromObject({
        "symbols.$": "States.Array($.symbol)",
      }),
      resultPath: "$.fundamentalsResult",
      retryOnServiceExceptions: true,
    });
    collectFundamentals.addRetry({ maxAttempts: 2, backoffRate: 2 });

    const parallelCollectors = new sfn.Parallel(this, "ParallelCollectors", {
      resultPath: "$.collectorResults",
    });
    parallelCollectors.branch(collectPrice);
    parallelCollectors.branch(collectAnnouncements);
    parallelCollectors.branch(collectConcalls);
    parallelCollectors.branch(collectFundamentals);

    const analyzeStock = new tasks.LambdaInvoke(this, "AnalyzeStock", {
      lambdaFunction: analyzerFn,
      payload: sfn.TaskInput.fromObject({
        "symbols.$": "States.Array($.symbol)",
        "stock_meta.$": "$.stock_meta",
      }),
      retryOnServiceExceptions: true,
    });
    analyzeStock.addRetry({ maxAttempts: 2, backoffRate: 2 });

    // Per-stock chain: collect in parallel → then analyze
    // Catch errors per-stock so one failure doesn't kill the whole pipeline
    const stockFailed = new sfn.Pass(this, "StockFailed", {
      parameters: {
        "symbol.$": "$.symbol",
        "error": "Stock processing failed",
      },
      resultPath: "$",
    });

    parallelCollectors.addCatch(stockFailed, { resultPath: "$.collectorError" });
    analyzeStock.addCatch(stockFailed, { resultPath: "$.analyzerError" });

    const perStockPipeline = parallelCollectors.next(analyzeStock);

    const processAllStocks = new sfn.Map(this, "ProcessAllStocks", {
      itemsPath: "$.portfolio.symbols",
      itemSelector: {
        "symbol.$": "$$.Map.Item.Value",
        "stock_meta.$": "$.portfolio.stock_meta",
      },
      maxConcurrency: 10,
      resultPath: "$.results",
    });
    processAllStocks.itemProcessor(perStockPipeline);

    const definition = getPortfolio.next(processAllStocks);

    const stateMachine = new sfn.StateMachine(this, "AnalysisPipeline", {
      stateMachineName: "StockMaster-AnalysisPipeline",
      definitionBody: sfn.DefinitionBody.fromChainable(definition),
      timeout: cdk.Duration.minutes(45),
    });

    // EventBridge: 4:00 PM IST (10:30 UTC) weekdays
    const rule = new cdk.aws_events.Rule(this, "DailyAnalysisRule", {
      schedule: cdk.aws_events.Schedule.cron({
        minute: "30",
        hour: "10",
        weekDay: "MON-FRI",
      }),
    });
    rule.addTarget(new cdk.aws_events_targets.SfnStateMachine(stateMachine));

    // Grant upload function permission to trigger pipeline after concall upload
    uploadFn.addEnvironment("STATE_MACHINE_ARN", stateMachine.stateMachineArn);
    stateMachine.grantStartExecution(uploadFn);

    // Grant portfolio function permission to trigger pipeline for newly added stocks
    portfolioFn.addEnvironment("STATE_MACHINE_ARN", stateMachine.stateMachineArn);
    stateMachine.grantStartExecution(portfolioFn);

    // --- CloudFront Distribution ---

    const distribution = new cloudfront.Distribution(this, "Distribution", {
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(frontendBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      },
      defaultRootObject: "index.html",
      errorResponses: [
        {
          httpStatus: 404,
          responseHttpStatus: 200,
          responsePagePath: "/index.html",
        },
      ],
    });

    // --- API Gateway ---

    const api = new apigateway.RestApi(this, "StockMasterApi", {
      restApiName: "StockMaster API",
      defaultCorsPreflightOptions: {
        allowOrigins: apigateway.Cors.ALL_ORIGINS,
        allowMethods: apigateway.Cors.ALL_METHODS,
        allowHeaders: ["Content-Type", "Authorization", "x-api-key"],
      },
      defaultMethodOptions: {
        apiKeyRequired: true,
      },
    });

    // API Key + Usage Plan
    const apiKey = api.addApiKey("StockMasterApiKey", {
      apiKeyName: "StockMaster-Key",
    });
    const usagePlan = api.addUsagePlan("StockMasterUsagePlan", {
      name: "StockMaster-Plan",
      throttle: { rateLimit: 50, burstLimit: 100 },
    });
    usagePlan.addApiStage({ stage: api.deploymentStage });
    usagePlan.addApiKey(apiKey);

    const portfolioIntegration = new apigateway.LambdaIntegration(portfolioFn);
    const stocks = api.root.addResource("stocks");
    stocks.addMethod("GET", portfolioIntegration);
    stocks.addMethod("POST", portfolioIntegration);
    const stockSymbol = stocks.addResource("{symbol}");
    stockSymbol.addMethod("DELETE", portfolioIntegration);

    const analysisIntegration = new apigateway.LambdaIntegration(analysisFn);
    const analysis = api.root.addResource("analysis");
    analysis.addMethod("GET", analysisIntegration);
    const analysisSymbol = analysis.addResource("{symbol}");
    analysisSymbol.addMethod("GET", analysisIntegration);

    // POST /analyze → starts the Step Functions execution
    const startAnalyzeFn = new lambda.Function(this, "StartAnalyzeFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "index.handler",
      code: lambda.Code.fromInline(`
import json, os, boto3
from datetime import datetime

sfn_client = boto3.client("stepfunctions")
STATE_MACHINE_ARN = os.environ["STATE_MACHINE_ARN"]

def handler(event, context):
    execution = sfn_client.start_execution(
        stateMachineArn=STATE_MACHINE_ARN,
        name=f"api-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}",
        input="{}",
    )
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps({
            "message": "Analysis pipeline started",
            "executionArn": execution["executionArn"],
        }),
    }
`),
      environment: { STATE_MACHINE_ARN: stateMachine.stateMachineArn },
      timeout: cdk.Duration.seconds(10),
    });
    stateMachine.grantStartExecution(startAnalyzeFn);

    const analyze = api.root.addResource("analyze");
    analyze.addMethod("POST", new apigateway.LambdaIntegration(startAnalyzeFn));

    const upload = api.root.addResource("upload");
    upload.addMethod("POST", new apigateway.LambdaIntegration(uploadFn));

    // --- Profile Upload ---
    const profileFn = new lambda.Function(this, "ProfileFunction", {
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(backendRoot, "functions", "profile")),
      environment: {
        DATA_BUCKET: dataBucket.bucketName,
        ANALYZER_FUNCTION_NAME: analyzerFn.functionName,
      },
      timeout: cdk.Duration.minutes(2),
      memorySize: 256,
    });
    dataBucket.grantReadWrite(profileFn);
    analyzerFn.grantInvoke(profileFn);
    profileFn.addToRolePolicy(
      new cdk.aws_iam.PolicyStatement({
        actions: ["bedrock:InvokeModel"],
        resources: ["*"],
      })
    );
    const profile = api.root.addResource("profile");
    profile.addMethod("POST", new apigateway.LambdaIntegration(profileFn));
    const profileSymbol = profile.addResource("{symbol}");
    profileSymbol.addMethod("GET", new apigateway.LambdaIntegration(profileFn));

    // --- Frontend Deployment ---

    new s3deploy.BucketDeployment(this, "DeployFrontend", {
      sources: [s3deploy.Source.asset("../frontend/dist")],
      destinationBucket: frontendBucket,
      distribution,
      distributionPaths: ["/*"],
    });

    // --- Outputs ---

    new cdk.CfnOutput(this, "CloudFrontURL", {
      value: `https://${distribution.distributionDomainName}`,
      description: "Frontend URL",
    });

    new cdk.CfnOutput(this, "ApiUrl", {
      value: api.url,
      description: "API Gateway URL",
    });

    new cdk.CfnOutput(this, "ApiKeyId", {
      value: apiKey.keyId,
      description: "API Key ID (use 'aws apigateway get-api-key --api-key ID --include-value' to get the value)",
    });

    new cdk.CfnOutput(this, "DataBucketName", {
      value: dataBucket.bucketName,
      description: "Data storage bucket",
    });

    new cdk.CfnOutput(this, "StateMachineArn", {
      value: stateMachine.stateMachineArn,
      description: "Analysis pipeline Step Functions ARN",
    });
  }
}
