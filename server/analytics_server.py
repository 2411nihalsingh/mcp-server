from fastmcp import FastMCP, Context
import pandas as pd
import numpy as np
from datetime import datetime

mcp = FastMCP(name="Inventory Analysis Server")

@mcp.tool()
async def run_abc_analysis(ctx: Context,excel_uri: str="data/automotive_inventory_master.xlsx") -> dict:
    """
    Perform ABC analysis on the provided Excel file URI.
    """
    try:
        await  ctx.info(f" Reading Excel file from path: {excel_uri}")
        df = pd.read_excel(excel_uri)

        if 'annual_usage' not in df.columns:
            return {'error': 'annual_usage column is missing'}

        df['annual_value'] = df['annual_usage'] * df['unit_cost']
        df_sorted = df.sort_values('annual_value', ascending=False).reset_index(drop=True)

        total_value = df_sorted['annual_value'].sum()
        if total_value == 0:
            return {'error': 'total annual value is zero'}

        df_sorted['cumulative_value'] = df_sorted['annual_value'].cumsum()
        df_sorted['value_percentage'] = df_sorted['cumulative_value'] / total_value * 100
        df_sorted['count_percentage'] = (df_sorted.index+1) / len(df_sorted) * 100

        df_sorted['abc_class'] = np.select(
            [df_sorted['value_percentage'] <= 80,
             df_sorted['value_percentage'] <= 95],
            ['A', 'B'],
            default='C'
        )

        abc_summary = df_sorted.groupby('abc_class').agg({
            'sku':'count', 'annual_value':'sum', 'quantity_on_hand':'sum', 'total_cost':'sum'
        }).rename(columns={'sku': 'sku_count'}).reset_index()
        abc_summary['value_percentage'] = abc_summary['annual_value'] / total_value * 100
        abc_summary['count_percentage'] = abc_summary['sku_count'] / len(df_sorted) * 100

        # Recommendation part

        recommendations = []

        # A-Class Analysis
        a_parts = df_sorted[df_sorted['abc_class'] == 'A']
        if not a_parts.empty:
            # Average inventory turnover for A items
            avg_turnover_a = a_parts.get('inventory_turnover', pd.Series([0])).mean()
            if avg_turnover_a < 6:
                recommendations.append({
                    'class': 'A',
                    'type': 'turnover',
                    'message': f"A-class parts have low turnover ({avg_turnover_a:.1f}). Consider reducing safety stock.",
                    'priority': 'high'
                })

            # A-class parts that are overstocked
            if 'reorder_quantity' in a_parts.columns:
                high_stock_a = a_parts[a_parts['quantity_on_hand'] > a_parts['reorder_quantity'] * 2]
                if not high_stock_a.empty:
                    recommendations.append({
                        'class': 'A',
                        'type': 'overstock',
                        'message': f"{len(high_stock_a)} A-class parts are overstocked (QOH > 2× reorder quantity).",
                        'priority': 'medium'
                    })

        # C-Class Analysis
        c_parts = df_sorted[df_sorted['abc_class'] == 'C']
        if not c_parts.empty:
            total_inventory_cost = df_sorted['total_cost'].sum()
            c_class_cost = c_parts['total_cost'].sum()

            if total_inventory_cost > 0 and c_class_cost > total_inventory_cost * 0.15:
                c_percent = c_class_cost / total_inventory_cost * 100
                recommendations.append({
                    'class': 'C',
                    'type': 'excess_value',
                    'message': f"C-class parts hold {c_percent:.1f}% of total inventory value. Consider reducing or obsoleting them.",
                    'priority': 'medium'
                })

        result = {
            'timestamp': datetime.now().isoformat(),
            'total_parts': len(df_sorted),
            'total_value': float(total_value),
            'abc_summary': abc_summary.to_dict('records'),
            'pareto_data': df_sorted[['sku','description','annual_value','value_percentage','abc_class']].head(50).to_dict('records'),
            'recommendations': recommendations
        }
        return result

    except Exception as e:
        await ctx.error(f"Error during analysis: {e}")
        return {'error': str(e)}

@mcp.tool()
async def run_inventory_valuation(ctx: Context,excel_uri: str="data/automotive_inventory_master.xlsx") -> dict:
    """
    Perform inventory valuation (FIFO, LIFO, WAC) on the provided Excel file URI.
    """
    try:
        await ctx.info(f"📦 Reading inventory file from: {excel_uri}")
        df = pd.read_excel(excel_uri)

        required_columns = ['sku', 'quantity_on_hand', 'unit_cost', 'standard_cost', 'average_cost']
        missing_columns = [col for col in required_columns if col not in df.columns]
        if missing_columns:
            return {'error': f"Missing required columns: {', '.join(missing_columns)}"}


        def apply_inventory_valuation(row):
            qoh = row['quantity_on_hand']
            fifo_value = qoh * row['unit_cost']
            lifo_value = qoh * row['standard_cost']
            wac_value = qoh * row['average_cost']
            return pd.Series({
                'FIFO_Valuation': fifo_value,
                'LIFO_Valuation': lifo_value,
                'WAC_Valuation': wac_value
            })

        valuation_df = df.apply(apply_inventory_valuation, axis=1)
        # df_combined = pd.concat([df, valuation_df], axis=1)

        total_fifo = valuation_df['FIFO_Valuation'].sum()
        total_lifo = valuation_df['LIFO_Valuation'].sum()
        total_wac = valuation_df['WAC_Valuation'].sum()

        await ctx.info(" Inventory valuation completed.")

        return {
            'timestamp': datetime.now().isoformat(),
            'total_items': len(df),
            'total_fifo_value': float(total_fifo),
            'total_lifo_value': float(total_lifo),
            'total_wac_value': float(total_wac),
            # 'valuation_summary': df_combined[['sku', 'quantity_on_hand', 'FIFO_Valuation', 'LIFO_Valuation', 'WAC_Valuation']].to_dict('records')
        }

    except Exception as e:
        await ctx.error(f"Error during inventory valuation: {e}")
        return {'error': str(e)}

@mcp.tool()
async def run_turnover_diagnostics(ctx: Context,excel_uri: str="data/automotive_inventory_master.xlsx") -> dict:
    """
    Perform detailed turnover analysis with categorization, opportunity detection, and insights.
    """
    try:
        await ctx.info(f"Loading inventory data from: {excel_uri}")
        df = pd.read_excel(excel_uri)

        required_cols = ['sku', 'annual_usage', 'quantity_on_hand', 'total_cost']
        missing = [col for col in required_cols if col not in df.columns]
        if missing:
            return {'error': f"Missing required columns: {', '.join(missing)}"}

        if 'inventory_turnover' not in df.columns:
            df['inventory_turnover'] = np.where(
                df['quantity_on_hand'] > 0,
                df['annual_usage'] / df['quantity_on_hand'],
                0
            )

        df['turnover_category'] = np.select(
            [
                df['inventory_turnover'] >= 10,
                df['inventory_turnover'] >= 5,
                df['inventory_turnover'] >= 2,
                df['inventory_turnover'] >= 0.5,
                df['inventory_turnover'] >= 0
            ],
            ['Very Fast', 'Fast', 'Medium', 'Slow', 'Very Slow'],
            default='No Movement'
        )

        turnover_summary = df.groupby('turnover_category').agg({
            'sku': 'count',
            'total_cost': 'sum',
            'inventory_turnover': 'mean'
        }).reset_index()

        total_cost_all = df['total_cost'].sum()
        turnover_summary['value_percentage'] = turnover_summary['total_cost'] / total_cost_all * 100

        if 'category' in df.columns:
            category_turnover = df.groupby('category').agg({
                'inventory_turnover': 'mean',
                'total_cost': 'sum',
                'sku': 'count'
            }).round(2).reset_index().sort_values('inventory_turnover', ascending=False)
        else:
            category_turnover = pd.DataFrame()

        opportunities = []

        slow_high_value = df[
            (df['inventory_turnover'] < 2) &
            (df['total_cost'] > df['total_cost'].quantile(0.8))
        ]

        if not slow_high_value.empty:
            opportunities.append({
                'type': 'slow_high_value',
                'count': len(slow_high_value),
                'value': float(slow_high_value['total_cost'].sum()),
                'message': f"{len(slow_high_value)} high-value parts with slow turnover",
                'recommendation': "Consider stock reduction or alternative sourcing"
            })

        if 'quantity_available' in df.columns and 'reorder_point' in df.columns:
            fast_low_stock = df[
                (df['inventory_turnover'] > 8) &
                (df['quantity_available'] <= df['reorder_point'] * 1.2)
            ]

            if not fast_low_stock.empty:
                opportunities.append({
                    'type': 'fast_low_stock',
                    'count': len(fast_low_stock),
                    'message': f"{len(fast_low_stock)} fast-moving parts have critically low stock.",
                    'recommendation': "Consider increasing safety stock or reorder quantities"
                })

        result = {
            'timestamp': datetime.now().isoformat(),
            'overall_turnover': float(df['inventory_turnover'].mean()),
            'median_turnover': float(df['inventory_turnover'].median()),
            'turnover_summary': turnover_summary.to_dict('records'),
            'category_turnover': category_turnover.to_dict('records') if not category_turnover.empty else [],
            'opportunities': opportunities,
            'top_performers': df.nlargest(20, 'inventory_turnover')[['sku', 'description', 'inventory_turnover', 'total_cost']].to_dict('records'),
            'bottom_performers': df.nsmallest(20, 'inventory_turnover')[['sku', 'description', 'inventory_turnover', 'total_cost']].to_dict('records')
        }

        await ctx.info("Turnover diagnostics completed.")
        return result

    except Exception as e:
        await ctx.error(f" Error in turnover analysis: {e}")
        return {'error': str(e)}

@mcp.tool()
async def run_slow_moving_report(ctx: Context,excel_uri: str="data/automotive_inventory_master.xlsx") -> dict:
    """
    Generate a slow-moving inventory report based on low inventory turnover.
    """
    try:
        await ctx.info(f"Loading inventory data for slow-moving analysis: {excel_uri}")
        df = pd.read_excel(excel_uri)

        required_cols = ['sku', 'description', 'annual_usage', 'quantity_on_hand', 'total_cost']
        missing = [col for col in required_cols if col not in df.columns]
        if missing:
            return {'error': f"Missing required columns: {', '.join(missing)}"}

        if 'inventory_turnover' not in df.columns:
            df['inventory_turnover'] = np.where(
                df['quantity_on_hand'] > 0,
                df['annual_usage'] / df['quantity_on_hand'],
                0
            )

        slow_threshold = 2.0

        slow_movers = df[df['inventory_turnover'] < slow_threshold].copy()
        slow_movers.sort_values('total_cost', ascending=False, inplace=True)

        if slow_movers.empty:
            await ctx.info(" No slow-moving items detected based on current threshold.")
            return {
                'timestamp': datetime.now().isoformat(),
                'slow_moving_count': 0,
                'message': 'No items below turnover threshold.',
                'items': []
            }


        if 'last_movement_date' in slow_movers.columns:
            slow_movers['last_movement_days'] = (datetime.now() - pd.to_datetime(slow_movers['last_movement_date'])).dt.days

        result = {
            'timestamp': datetime.now().isoformat(),
            'slow_moving_count': len(slow_movers),
            'total_slow_moving_value': float(slow_movers['total_cost'].sum()),
            'threshold_turnover': slow_threshold,
            'items': slow_movers[[
                'sku', 'description', 'quantity_on_hand', 'annual_usage',
                'inventory_turnover', 'total_cost'
            ] + (['last_movement_date', 'last_movement_days'] if 'last_movement_date' in slow_movers.columns else [])
            ].head(100).to_dict('records')
        }

        await ctx.info(f"⚠️ Identified {len(slow_movers)} slow-moving items.")
        return result

    except Exception as e:
        await ctx.error(f" Error generating slow-moving report: {e}")
        return {'error': str(e)}

@mcp.tool()
async def run_shortage_analysis(ctx: Context,excel_uri: str="data/automotive_inventory_master.xlsx") -> dict:
    """
    Identify items that are below their reorder point and at risk of shortage.
    """
    try:
        await ctx.info(f"📦 Loading inventory data for shortage analysis from: {excel_uri}")
        df = pd.read_excel(excel_uri)

        required_cols = ['sku', 'description', 'quantity_on_hand', 'quantity_available', 'reorder_point']
        missing = [col for col in required_cols if col not in df.columns]
        if missing:
            return {'error': f"Missing required columns: {', '.join(missing)}"}

        shortages = df[df['quantity_available'] <= df['reorder_point']].copy()
        shortages.sort_values('quantity_available', inplace=True)

        shortages['shortage_status'] = np.select(
            [
                shortages['quantity_available'] <= 0,
                shortages['quantity_available'] <= shortages['reorder_point'] * 0.5
            ],
            ['critical', 'moderate'],
            default='low'
        )

        result = {
            'timestamp': datetime.now().isoformat(),
            'shortage_count': len(shortages),
            'critical_count': int((shortages['shortage_status'] == 'critical').sum()),
            'items': shortages[[
                'sku', 'description', 'quantity_on_hand', 'quantity_available',
                'reorder_point', 'shortage_status'
            ] + (['lead_time_days'] if 'lead_time_days' in shortages.columns else [])
            ].to_dict('records')
        }

        await ctx.info(f"Shortage analysis complete. {len(shortages)} items below reorder point.")
        return result

    except Exception as e:
        await ctx.error(f" Error during shortage analysis: {e}")
        return {'error': str(e)}

if __name__ == "__main__":
    mcp.run()