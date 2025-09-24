from flask import Blueprint, render_template, jsonify, request
import csv
import os
import json

# 1. Define a new blueprint for this app
text_summarizer_bp = Blueprint(
    'text_summarizer_bp',
    __name__,
    template_folder='templates',
    static_folder='static'
)

# 2. Define the routes for this app
@text_summarizer_bp.route('/')
def index():
    """
    Display the career path CSV as an interactive table.
    """
    table_rows = []
    table_headers = []

    # Resolve CSV absolute path robustly
    csv_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), '../../../data/clique_detection_results.csv')
    )

    try:
        with open(csv_path, 'r', encoding='utf-8-sig', newline='') as f:
            # Try to detect whether the first row is a header
            sample = f.read(2048)
            f.seek(0)
            try:
                has_header = csv.Sniffer().has_header(sample)
            except csv.Error:
                has_header = True  # fallback: assume header exists

            reader = csv.reader(f)
            rows = [
                [cell.strip() for cell in row]
                for row in reader
                if any(cell.strip() for cell in row)
            ]

            if rows:
                if has_header:
                    table_headers = rows[0]
                    table_rows = rows[1:]
                else:
                    num_cols = len(rows[0])
                    table_headers = [f'Column {i + 1}' for i in range(num_cols)]
                    table_rows = rows
    except FileNotFoundError:
        print(f"Error: The file at {csv_path} was not found.")
    except Exception as exc:
        print(f"Error reading CSV: {exc}")

    # Render template with processed headers and rows
    return render_template('summary.html', table_data=table_rows, table_headers=table_headers)

# Network graph API endpoint
@text_summarizer_bp.route('/api/network-data')
def network_data():
    """
    Return JSON data for network graph visualization.
    For performance, limit to larger groups (size >= 10).
    """
    nodes = []
    links = []
    groups = {}
    group_sizes = {}
    
    # Resolve CSV absolute path robustly
    csv_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), '../../../data/clique_detection_results.csv')
    )
    
    try:
        with open(csv_path, 'r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            
            # First pass: collect all data and group sizes
            all_data = []
            for row in reader:
                name = row.get('name', '').strip()
                career_group = row.get('clique_group', '').strip()
                similarity_group = row.get('similarity_group', '').strip()
                entity = row.get('extracted_entity', '').strip()
                
                if not name or not career_group:
                    continue
                
                all_data.append({
                    'name': name,
                    'group': career_group,
                    'similarity_group': similarity_group,
                    'entity': entity,
                    'job_code': row.get('job_code', ''),
                    'start_date': row.get('start_date', ''),
                    'end_date': row.get('end_date', '')
                })
                
                # Count group sizes
                if career_group not in group_sizes:
                    group_sizes[career_group] = 0
                group_sizes[career_group] += 1
            
            # Multi-tier display strategy for optimal visualization
            # Tier 1: Large groups (≥50) - ideal for 14-16" screens
            # Tier 2: Medium groups (≥30) - moderate detail 
            # Tier 3: Small groups (≥15) - high detail
            
            from flask import request
            display_mode = request.args.get('mode', 'optimal')  # optimal, medium, detailed
            
            if display_mode == 'optimal':
                MIN_GROUP_SIZE = 50  # ~350 nodes, 7 groups - best performance
            elif display_mode == 'medium':
                MIN_GROUP_SIZE = 45  # ~800 nodes, reasonable for browser
            elif display_mode == 'detailed':
                MIN_GROUP_SIZE = 40  # ~1300 nodes, maximum safe limit
            else:  # fallback
                MIN_GROUP_SIZE = 50
                
            large_groups = {g: size for g, size in group_sizes.items() if size >= MIN_GROUP_SIZE}
            
            # Second pass: create nodes only for members of larger groups
            for person in all_data:
                if person['group'] in large_groups:
                    nodes.append({
                        'id': person['name'],
                        'name': person['name'],
                        'group': person['group'],
                        'similarity_group': person['similarity_group'],
                        'entity': person['entity'],
                        'job_code': person['job_code'],
                        'start_date': person['start_date'],
                        'end_date': person['end_date'],
                        'group_size': large_groups[person['group']]
                    })
                    
                    # Group people by clique_group for creating links
                    if person['group'] not in groups:
                        groups[person['group']] = []
                    groups[person['group']].append(person['name'])
    
        # Create links within each career group (clique) - limit to avoid too many links
        for group_id, members in groups.items():
            group_size = len(members)
            # For large groups, limit connections to avoid performance issues
            if group_size <= 20:
                # Full mesh for small groups
                for i, member1 in enumerate(members):
                    for member2 in members[i+1:]:
                        links.append({
                            'source': member1,
                            'target': member2,
                            'group': group_id
                        })
            else:
                # For large groups, connect each member to a few others
                import random
                random.seed(42)  # Consistent results
                for member in members:
                    # Connect each member to 5-8 random others in the same group
                    others = [m for m in members if m != member]
                    connections = min(8, len(others))
                    targets = random.sample(others, connections)
                    for target in targets:
                        # Avoid duplicate links
                        if member < target:  # Ensure consistent ordering
                            links.append({
                                'source': member,
                                'target': target,
                                'group': group_id
                            })
    
    except Exception as exc:
        print(f"Error reading CSV for network data: {exc}")
        return jsonify({'error': str(exc)}), 500
    
    return jsonify({
        'nodes': nodes,
        'links': links,
        'stats': {
            'total_people': len(nodes),
            'total_groups': len(groups),
            'largest_group_size': max(len(members) for members in groups.values()) if groups else 0,
            'min_group_size_shown': MIN_GROUP_SIZE,
            'total_people_in_data': len(all_data) if 'all_data' in locals() else 0,
            'total_groups_in_data': len(group_sizes) if 'group_sizes' in locals() else 0
        }
    })

# Sankey diagram API endpoint
@text_summarizer_bp.route('/api/sankey-data')
def sankey_data():
    """
    Return JSON data for Sankey diagram visualization of talent flow.
    """
    from datetime import datetime
    import collections
    
    # Resolve CSV absolute path robustly
    csv_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), '../../../data/clique_detection_results.csv')
    )
    
    try:
        # Get flow threshold parameter
        min_flow = int(request.args.get('min_flow', 3))  # Minimum flow count to display
        
        # Build career paths by person
        people_careers = collections.defaultdict(list)
        
        with open(csv_path, 'r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            
            for row in reader:
                name = row.get('name', '').strip()
                company = row.get('extracted_entity', '').strip()
                start_date = row.get('start_date', '').strip()
                end_date = row.get('end_date', '').strip()
                clique = row.get('clique_group', '').strip()
                
                if name and company and start_date:
                    try:
                        start_datetime = datetime.strptime(start_date.split(' ')[0], '%Y-%m-%d')
                        people_careers[name].append({
                            'company': company,
                            'start_date': start_datetime,
                            'end_date': end_date,
                            'clique': clique
                        })
                    except:
                        pass
        
        # Sort career paths by time
        for name in people_careers:
            people_careers[name].sort(key=lambda x: x['start_date'])
        
        # Calculate talent flows between companies
        flow_counts = collections.defaultdict(int)
        company_stats = collections.defaultdict(lambda: {'in': 0, 'out': 0, 'cliques': set()})
        
        for name, career in people_careers.items():
            if len(career) > 1:  # Only consider people with multiple jobs
                for i in range(len(career) - 1):
                    from_company = career[i]['company']
                    to_company = career[i + 1]['company']
                    from_clique = career[i]['clique']
                    to_clique = career[i + 1]['clique']
                    
                    if from_company != to_company:  # Actual flow between different companies
                        flow_counts[(from_company, to_company)] += 1
                        company_stats[from_company]['out'] += 1
                        company_stats[from_company]['cliques'].add(from_clique)
                        company_stats[to_company]['in'] += 1
                        company_stats[to_company]['cliques'].add(to_clique)
        
        # Remove circular flows to prevent Sankey diagram errors
        flows_to_remove = []
        for (from_comp, to_comp), count in flow_counts.items():
            reverse_flow = (to_comp, from_comp)
            if reverse_flow in flow_counts:
                # Keep only the larger flow, remove the smaller one
                if count < flow_counts[reverse_flow]:
                    flows_to_remove.append((from_comp, to_comp))
                elif count == flow_counts[reverse_flow] and from_comp > to_comp:
                    # If equal, keep alphabetically first one
                    flows_to_remove.append((from_comp, to_comp))
        
        # Remove circular flows
        for flow_key in flows_to_remove:
            del flow_counts[flow_key]
        
        # Filter flows by minimum threshold
        significant_flows = {k: v for k, v in flow_counts.items() if v >= min_flow}
        
        # Get companies involved in significant flows
        involved_companies = set()
        for (from_comp, to_comp) in significant_flows.keys():
            involved_companies.add(from_comp)
            involved_companies.add(to_comp)
        
        # Build nodes
        nodes = []
        for company in involved_companies:
            stats = company_stats[company]
            nodes.append({
                'id': company,
                'name': company,
                'total_flow': stats['in'] + stats['out'],
                'inflow': stats['in'],
                'outflow': stats['out'],
                'clique_count': len(stats['cliques'])
            })
        
        # Build links
        links = []
        for (from_comp, to_comp), count in significant_flows.items():
            links.append({
                'source': from_comp,
                'target': to_comp,
                'value': count
            })
        
        # Sort by flow value for better visualization
        links.sort(key=lambda x: x['value'], reverse=True)
        nodes.sort(key=lambda x: x['total_flow'], reverse=True)
        
        return jsonify({
            'nodes': nodes,
            'links': links,
            'stats': {
                'total_companies': len(nodes),
                'total_flows': len(links),
                'total_people_moved': sum(link['value'] for link in links),
                'min_flow_threshold': min_flow,
                'largest_flow': max(link['value'] for link in links) if links else 0
            }
        })
    
    except Exception as exc:
        print(f"Error reading CSV for sankey data: {exc}")
        return jsonify({'error': str(exc)}), 500

# You can add more routes and logic here, like a '/summarize' POST route.
