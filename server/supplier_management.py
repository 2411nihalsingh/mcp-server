from fastmcp import FastMCP, Context
import pandas as pd
import json
from datetime import datetime, timedelta
from typing import Optional,List,Union
from dataclasses import dataclass

mcp = FastMCP(name="Supplier Management Server")

@dataclass
class KPIMetric:
    name: str
    description: str
    target: float
    current_value: Optional[float] = None
    trend: Optional[str] = None

def _calculate_single_kpi(kpi_name: str, df: pd.DataFrame) -> Optional[float]:
    if kpi_name == "Inventory Turnover":
        if 'inventory_turnover' in df.columns:
            return float(df['inventory_turnover'].mean())
        elif 'annual_usage' in df.columns and 'quantity_on_hand' in df.columns:
            total_usage = df['annual_usage'].sum()
            avg_inventory = df['quantity_on_hand'].mean()
            return float(total_usage / avg_inventory) if avg_inventory > 0 else 0.0
        return 0.0

    elif kpi_name == "Fill Rate":
        in_stock = (df['quantity_available'] > 0).sum()
        total_active = len(df[df.get('status', 'Active') == 'Active'])
        return float(in_stock / total_active * 100) if total_active > 0 else 0.0

    elif kpi_name == "Stock Accuracy":
        total_parts = len(df)
        quality_issues = 0
        if (df['quantity_on_hand'] < 0).any():
            quality_issues += (df['quantity_on_hand'] < 0).sum()
        if df['description'].isna().any():
            quality_issues += df['description'].isna().sum()
        if (df['unit_cost'] <= 0).any():
            quality_issues += (df['unit_cost'] <= 0).sum()
        return float(max(85.0, 100.0 - (quality_issues / total_parts * 15)))

    elif kpi_name == "Carrying Cost":
        carrying_rate = 0.20  # Default 20%
        total_value = df['total_cost'].sum()
        return float(total_value * carrying_rate)

    elif kpi_name == "Dead Stock Value":
        if 'last_issue_date' in df.columns:
            df_copy = df.copy()
            df_copy['last_issue_date'] = pd.to_datetime(df_copy['last_issue_date'], errors='coerce')
            cutoff_date = datetime.now() - timedelta(days=365)
            dead_stock = df_copy[(df_copy['last_issue_date'] < cutoff_date) & (df_copy['quantity_on_hand'] > 0)]
            return float(dead_stock['total_cost'].sum())
        return 0.0

    return None

def _calculate_kpi_trend(kpi_name: str, current_value: float, previous_data: dict) -> str:
    previous_value = previous_data.get(kpi_name, {}).get("current_value")
    if previous_value is None:
        return "stable"

    if previous_value == 0:
        return "up" if current_value > 0 else "stable"

    change_percent = (current_value - previous_value) / previous_value * 100
    if abs(change_percent) < 2:
        return "stable"
    elif change_percent > 0:
        return "up"
    else:
        return "down"

@mcp.tool()
async def get_supplier_kpis(excel_uri: str, ctx: Context) -> dict:
    """
    Calculate inventory KPIs to check supplier's performance and return current metrics + trends.
    """
    try:
        df = pd.read_excel(excel_uri)
        df['last_issue_date'] = pd.to_datetime(df['last_issue_date'], errors='coerce')
        cutoff = datetime.now() - timedelta(days=365)
        carrying_rate = 0.20

        result = {}

        for supplier, group in df.groupby("primary_supplier"):
            total_parts = len(group)
            available_parts = (group['quantity_available'] > 0).sum()
            active_parts = len(group[group.get('status', 'Active') == 'Active'])

            turnover = group['annual_usage'].sum() / group['quantity_on_hand'].mean() if group['quantity_on_hand'].mean() > 0 else 0.0
            fill_rate = (available_parts / active_parts) * 100 if active_parts > 0 else 0.0
            carrying_cost = group['total_cost'].sum() * carrying_rate
            dead_stock_value = group[(group['last_issue_date'] < cutoff) & (group['quantity_on_hand'] > 0)]['total_cost'].sum()

            issues = 0
            if (group['quantity_on_hand'] < 0).any():
                issues += (group['quantity_on_hand'] < 0).sum()
            if group['description'].isna().any():
                issues += group['description'].isna().sum()
            if (group['unit_cost'] <= 0).any():
                issues += (group['unit_cost'] <= 0).sum()
            stock_accuracy = max(85.0, 100.0 - (issues / total_parts * 15)) if total_parts else 100.0

            result[supplier] = {
                "Fill Rate": round(fill_rate, 2),
                "Inventory Turnover": round(turnover, 2),
                "Carrying Cost": round(carrying_cost, 2),
                "Dead Stock Value": round(dead_stock_value, 2),
                "Stock Accuracy": round(stock_accuracy, 2)
            }

            snapshot = {
                "timestamp": datetime.now().isoformat(),
                "data": result
            }

            with open("kpis_latest.json", "w") as f:
                json.dump(snapshot, f, indent=2)

        await ctx.info("📦 Supplier KPIs generated.")
        return result

    except Exception as e:
        await ctx.error(f" Error in get_supplier_kpis: {e}")
        return {"error": str(e)}

@mcp.tool()
async def get_supplier_parts(supplier_name: str, excel_uri: str, ctx: Context) -> dict:
    """
    Return all parts supplied by a specific supplier.
    """
    try:
        await ctx.info(f" Looking up parts from supplier: {supplier_name}")
        df = pd.read_excel(excel_uri)

        if "primary_supplier" not in df.columns:
            return {"error": "'primary_supplier' column not found in data."}

        filtered_df = df[df['primary_supplier'].str.lower() == supplier_name.lower()]

        if filtered_df.empty:
            return {
                "message": f"No parts found for supplier: {supplier_name}",
                "count": 0,
                "items": []
            }

        result = {
            "supplier": supplier_name,
            "count": len(filtered_df),
            "items": filtered_df[[
                "sku", "description", "category", "quantity_on_hand",
                "quantity_available", "unit_cost", "total_cost", "status"
            ]].to_dict(orient="records")
        }

        await ctx.info(f"✅ Found {len(filtered_df)} parts for supplier '{supplier_name}'")
        return result

    except Exception as e:
        await ctx.error(f" Error fetching supplier parts: {e}")
        return {"error": str(e)}

@mcp.tool()
async def get_supplier_lead_times(excel_uri: str, ctx: Context) -> dict:
    """
    Calculate average lead times per supplier and flag inconsistent suppliers.
    """
    try:
        df = pd.read_excel(excel_uri)

        result = {}

        if 'lead_time_days' in df.columns and df['lead_time_days'].notna().any():
            # Use existing lead_time_days column
            df_valid = df[df['lead_time_days'] > 0]

            for supplier, group in df_valid.groupby('primary_supplier'):
                avg_lead_time = group['lead_time_days'].mean()
                std_lead_time = group['lead_time_days'].std()

                inconsistent = False
                if pd.notna(std_lead_time) and std_lead_time > 0.2 * avg_lead_time:
                    inconsistent = True

                action = "Monitor"
                if avg_lead_time > 30:
                    action = "Negotiate or switch supplier"
                elif inconsistent:
                    action = "Review lead time consistency"

                result[supplier] = {
                    "Average Lead Time (days)": round(avg_lead_time, 2),
                    "Lead Time Std Dev": round(std_lead_time, 2) if pd.notna(std_lead_time) else None,
                    "Inconsistent Lead Time": inconsistent,
                    "Recommended Action": action
                }

        elif 'last_receipt_date' in df.columns and 'last_issue_date' in df.columns:
            # Convert to datetime
            df['last_receipt_date'] = pd.to_datetime(df['last_receipt_date'], errors='coerce')
            df['last_issue_date'] = pd.to_datetime(df['last_issue_date'], errors='coerce')

            # Calculate lead time per row (days)
            df['calc_lead_time'] = (df['last_receipt_date'] - df['last_issue_date']).dt.days

            # Filter valid lead times
            df_valid = df[df['calc_lead_time'] >= 0]

            for supplier, group in df_valid.groupby('primary_supplier'):
                avg_lead_time = group['calc_lead_time'].mean()
                std_lead_time = group['calc_lead_time'].std()

                inconsistent = False
                if pd.notna(std_lead_time) and std_lead_time > 0.2 * avg_lead_time:
                    inconsistent = True

                action = "Monitor"
                if avg_lead_time > 30:
                    action = "Negotiate or switch supplier"
                elif inconsistent:
                    action = "Review lead time consistency"

                result[supplier] = {
                    "Average Lead Time (days)": round(avg_lead_time, 2),
                    "Lead Time Std Dev": round(std_lead_time, 2) if pd.notna(std_lead_time) else None,
                    "Inconsistent Lead Time": inconsistent,
                    "Recommended Action": action
                }

        await ctx.info("📦 Supplier lead times calculated.")
        return result

    except Exception as e:
        await ctx.error(f" Error in get_supplier_lead_times: {e}")
        return {"error": str(e)}

@mcp.tool()
async def cost_analysis(sku: str,historical_excel_uri: str,current_excel_uri: str,ctx: Context) -> dict:
    """
    Analyze unit cost trends for a specific SKU using historical and current Excel data.
    """
    try:
        await ctx.info(f"📦 Performing cost analysis for SKU: {sku}")

        df_2024 = pd.read_excel(historical_excel_uri)
        df_2025 = pd.read_excel(current_excel_uri)

        for df in [df_2024, df_2025]:
            df.columns = df.columns.str.strip().str.lower()

        df_2024["year"] = 2024
        df_2025["year"] = 2025

        combined_df = pd.concat([df_2024, df_2025], ignore_index=True)

        sku_df = combined_df[combined_df["sku"].str.lower() == sku.lower()]

        if sku_df.empty:
            await ctx.error(f"No records found for SKU '{sku}' in either dataset.")
            return {"message": f"No data found for SKU '{sku}'", "found": False}

        summary = {}
        for year in [2024, 2025]:
            year_df = sku_df[sku_df["year"] == year]
            if not year_df.empty:
                summary[year] = {
                    "average_cost": round(year_df["unit_cost"].mean(), 2),
                    "min_cost": round(year_df["unit_cost"].min(), 2),
                    "max_cost": round(year_df["unit_cost"].max(), 2),
                    "supplier": year_df["primary_supplier"].mode().iloc[0] if "primary_supplier" in year_df.columns else "Unknown",
                    "records": len(year_df)
                }

        if 2024 in summary and 2025 in summary:
            cost_2024 = summary[2024]["average_cost"]
            cost_2025 = summary[2025]["average_cost"]
            difference = round(cost_2025 - cost_2024, 2)
            percent_change = round((difference / cost_2024) * 100, 2) if cost_2024 != 0 else None
        else:
            difference = None
            percent_change = None

        result = {
            "sku": sku,
            "summary_by_year": summary,
            "cost_difference": difference,
            "percentage_change": percent_change,
            "trend": (
                "increased" if difference and difference > 0 else
                "decreased" if difference and difference < 0 else
                "no_change"
            ) if difference is not None else "unknown"
        }

        await ctx.info(f"✅ Cost analysis complete for SKU '{sku}'")
        return result

    except Exception as e:
        await ctx.error(f" Error during cost analysis: {e}")
        return {"error": str(e), "found": False}

@mcp.tool()
async def get_alternate_suppliers(excel_uri: str, description: Union[str, List[str]], ctx: Context) -> dict:
    """
    Return alternate suppliers for a given part description (or list of descriptions) with availability, lead time, and cost.
    """
    try:
        await ctx.info("📦 Loading inventory data...")
        df = pd.read_excel(excel_uri)

        required_columns = {"description", "primary_supplier", "quantity_available", "lead_time_days", "unit_cost"}
        missing = required_columns - set(df.columns)
        if missing:
            return {"error": f" Missing required columns: {', '.join(missing)}"}

        if isinstance(description, str):
            description = [description]

        result = {}

        for desc in description:
            matches = df[df['description'].str.lower() == desc.lower()]

            if matches.empty:
                result[desc] = {"message": "No suppliers found for this description."}
                continue

            alt_suppliers = []
            for _, row in matches.iterrows():
                supplier_info = {
                    "supplier": row.get("primary_supplier", "Unknown"),
                    "available": row.get("quantity_available", 0) > 0,
                    "lead_time_days": row.get("lead_time_days"),
                    "unit_cost": row.get("unit_cost")
                }
                alt_suppliers.append(supplier_info)

            result[desc] = alt_suppliers

        await ctx.info(f" Alternate suppliers lookup completed for {len(description)} description(s).")
        return result

    except Exception as e:
        await ctx.error(f" Error in get_alternate_suppliers_by_description: {e}")
        return {"error": str(e)}

@mcp.tool()
async def get_supplier_performance_scorecard(excel_uri: str, ctx: Context) -> dict:
    """
    Evaluate supplier scorecard using available inventory data.
    """
    try:
        await ctx.info("📦 Loading supplier inventory data...")
        df = pd.read_excel(excel_uri)

        # Validate required columns
        required_columns = {
            "primary_supplier", "lead_time_days", "quantity_available",
            "quantity_on_hand", "quantity_reserved", "quantity_in_transit",
            "unit_cost", "average_cost", "total_cost", "sku"
        }

        missing = required_columns - set(df.columns)
        if missing:
            return {"error": f" Missing required columns: {', '.join(missing)}"}

        # Compute performance metrics per supplier
        result = {}

        for supplier, group in df.groupby("primary_supplier"):
            total_skus = group['sku'].nunique()
            avg_lead_time = group['lead_time_days'].mean()
            total_quantity = group['quantity_on_hand'].sum() + group['quantity_reserved'].sum() + group['quantity_in_transit'].sum()
            availability_rate = (
                group['quantity_available'].sum() /
                (group['quantity_on_hand'].sum() + group['quantity_reserved'].sum())
                if (group['quantity_on_hand'].sum() + group['quantity_reserved'].sum()) > 0 else 0
            )
            avg_unit_cost = group['unit_cost'].mean()
            avg_total_cost = group['total_cost'].sum()

            result[supplier] = {
                "Number of SKUs Supplied": total_skus,
                "Average Lead Time (days)": round(avg_lead_time, 2),
                "Total Quantity Supplied": int(total_quantity),
                "Availability Rate (%)": round(availability_rate * 100, 2),
                "Average Unit Cost": round(avg_unit_cost, 2),
                "Total Inventory Cost": round(avg_total_cost, 2)
            }

        await ctx.info("✅ Supplier performance summary generated.")
        return result

    except Exception as e:
        await ctx.error(f" Error in get_supplier_summary_performance: {e}")
        return {"error": str(e)}

if __name__ == "__main__":
    mcp.run()
