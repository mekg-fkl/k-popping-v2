import json
import os
import re
import argparse
import sys

# Path to the weights file
WEIGHTS_FILE = os.path.join(os.path.dirname(__file__), 'weights.json')

def load_weights():
    """Load the weights JSON file."""
    if not os.path.exists(WEIGHTS_FILE):
        print(f"Error: {WEIGHTS_FILE} not found.")
        sys.exit(1)
    
    with open(WEIGHTS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def save_weights(weights):
    """Save the weights back to the JSON file."""
    with open(WEIGHTS_FILE, 'w', encoding='utf-8') as f:
        json.dump(weights, f, indent=4, ensure_ascii=False)

def main():
    parser = argparse.ArgumentParser(description="Manage K-pop analyzer weights/entities.")
    parser.add_argument("--add", help="Name of the entity to add (e.g. 'SMTR25')", type=str)
    parser.add_argument("--weight", help="Weight score for the new entity", type=int, default=20)
    parser.add_argument("--category", help="Category (artists, companies, keywords)", default="artists", choices=["artists", "companies", "keywords"])
    parser.add_argument("--remove", help="Name of the entity to remove", type=str)
    parser.add_argument("--list", help="List all entities in a category", action="store_true")
    
    args = parser.parse_args()
    
    weights = load_weights()
    updated = False
    
    # LIST
    if args.list:
        print(f"--- {args.category.upper()} ---")
        for k, v in sorted(weights.get(args.category, {}).items()):
            print(f"{k}: {v}")
        return

    # ADD
    if args.add:
        entity = args.add.lower().strip()
        category = args.category
        
        if category not in weights:
            weights[category] = {}
            
        if entity in weights[category]:
            print(f"'{entity}' already exists in '{category}' (Weight: {weights[category][entity]}). Updating weight to {args.weight}.")
        else:
            print(f"Adding '{entity}' to '{category}' with weight {args.weight}.")
            
        weights[category][entity] = args.weight
        updated = True

    # REMOVE
    if args.remove:
        entity = args.remove.lower().strip()
        category = args.category
        
        if entity in weights.get(category, {}):
            del weights[category][entity]
            print(f"Removed '{entity}' from '{category}'.")
            updated = True
        else:
            print(f"'{entity}' not found in '{category}'.")

    # SAVE
    if updated:
        save_weights(weights)
        print("weights.json updated successfully.")
    elif not args.list:
        parser.print_help()

if __name__ == "__main__":
    main()
